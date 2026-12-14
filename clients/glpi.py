"""GLPI REST client (target system).

Session lifecycle (spec section 2):
    GET /initSession   Authorization: user_token <token> + App-Token
                       -> {"session_token": "..."}
    every call         Session-Token + App-Token
    GET /killSession

Use the client as a context manager so killSession always runs, including on
exceptions.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import requests

from clients.errors import (
    ApiError,
    GlpiError,
    GlpiItemtypeNotFoundError,
    GlpiRightMissingError,
)
from config.settings import (
    CONTAINER_ID_ADDITIONAL_FIELDS,
    CONTAINER_ID_FATURAMENTO,
    DOCUMENT_MARKER_PREFIX,
    DOCUMENT_TYPE_FETCH_RANGE,
    DROPDOWN_FETCH_RANGE,
    ENTITY_FETCH_RANGE,
    GLPI_RIGHT_CREATE,
    GLPI_RIGHT_UPDATE,
    GLPI_RIGHTNAME_DOCUMENT,
    GLPI_RIGHTNAME_PROJECTTASK,
    HTTP_TIMEOUT_SECONDS,
    ITEMTYPE_ADDITIONAL_FIELDS,
    ITEMTYPE_DOCUMENT,
    ITEMTYPE_DOCUMENT_ITEM,
    ITEMTYPE_FATURAMENTO,
    ITEMTYPE_NOTEPAD,
    MARKER_SOURCES,
    NOTE_MARKER_PREFIX,
    SEARCH_FETCH_RANGE,
)
from report import messages

# Pause before the single re-read of a container row filled through its host.
FILL_READBACK_PAUSE_SECONDS = 3

OK_STATUS_CODES = frozenset({200, 201, 206, 207})


def _has_exact_marker(comment: Any, marker: str) -> bool:
    """True when `marker` is a whole line of `comment`.

    Line-anchored on purpose: the marker is written as the first line of the
    comment, so `rdmattachment:2931` cannot match `rdmattachment:29314`.
    """
    if not comment:
        return False
    return any(line.strip() == marker for line in str(comment).splitlines())


def _row_holds(row: dict, values: dict) -> bool:
    """Does a container row already carry every planned value?

    Compared as stripped text: GLPI answers dropdown ids as ints, text as
    str, and an unset column as None or "". A planned value the row lacks -
    or holds differently - means the row still needs writing.
    """
    for column, value in values.items():
        have = row.get(column)
        if str("" if have is None else have).strip() != str("" if value is None else value).strip():
            return False
    return True


def _error_code(payload: Any) -> str | None:
    """GLPI reports failures as ["ERROR_CODE", "human message"]."""
    if isinstance(payload, list) and payload and isinstance(payload[0], str):
        if payload[0].startswith("ERROR"):
            return payload[0]
    return None


class GlpiClient:
    def __init__(
        self,
        base_url: str,
        user_token: str,
        app_token: str,
        timeout: int = HTTP_TIMEOUT_SECONDS,
    ):
        self._base_url = base_url.rstrip("/")
        self._user_token = user_token
        self._app_token = app_token
        self._timeout = timeout
        self._session_token: str | None = None
        self._http = requests.Session()
        self._http.headers.update({"Content-Type": "application/json"})
        # Dropdown dictionaries cached at preflight: itemtype -> {lookup_key: id}
        self._dropdown_cache: dict[str, dict[str, int]] = {}
        # glpi_documenttypes extensions, loaded once at preflight. None means
        # "not loaded", which the report treats as "cannot warn", never as
        # "no extension is allowed".
        self._document_types: set[str] | None = None
        # Entity tree, loaded once at preflight: {normalised completename: id}.
        self._entity_cache: dict[str, int] | None = None
        # True once the session was widened to the whole entity tree, so a
        # renewed session is widened again before anything else reads.
        self._entity_root = False

    # -- session -----------------------------------------------------------

    def init_session(self) -> None:
        payload = self._request(
            "GET",
            "/initSession",
            headers={
                "Authorization": f"user_token {self._user_token}",
                "App-Token": self._app_token,
            },
            authenticated=False,
        )
        token = payload.get("session_token") if isinstance(payload, dict) else None
        if not token:
            raise GlpiError(messages.redact(f"initSession: resposta inesperada ({payload})"))
        self._session_token = token
        # The session token is a live credential too - never let it be echoed.
        messages.register_secrets([token])

    def kill_session(self) -> None:
        if not self._session_token:
            return
        try:
            self._request("GET", "/killSession")
        except GlpiError:
            # Closing the session is best-effort; a failure here must not mask
            # the real error that triggered the exit.
            pass
        finally:
            self._session_token = None

    def __enter__(self) -> "GlpiClient":
        self.init_session()
        return self

    def __exit__(self, *exc_info) -> None:
        self.kill_session()
        self._http.close()

    # -- low level ---------------------------------------------------------

    def _auth_headers(self) -> dict[str, str]:
        if not self._session_token:
            raise GlpiError("Sessão GLPI não iniciada.")
        return {
            "Session-Token": self._session_token,
            "App-Token": self._app_token,
        }

    def _request(
        self,
        method: str,
        path: str,
        params: dict | None = None,
        json_body: dict | None = None,
        headers: dict | None = None,
        authenticated: bool = True,
        _renewed: bool = False,
    ) -> Any:
        url = f"{self._base_url}{path}"
        request_headers = dict(headers or {})
        if authenticated:
            request_headers.update(self._auth_headers())

        try:
            response = self._http.request(
                method,
                url,
                params=params,
                json=json_body,
                headers=request_headers,
                timeout=self._timeout,
            )
        except requests.RequestException as exc:
            raise GlpiError(
                messages.redact(
                    messages.CONNECTION_ERROR.format(system="GLPI", detail=exc)
                )
            ) from exc

        try:
            payload = response.json()
        except ValueError:
            payload = None

        code = _error_code(payload)
        if code == "ERROR_SESSION_TOKEN_INVALID" and authenticated and not _renewed:
            # 2026-11-21: the final dashboard scan ran for hours, the session
            # expired, and 1643 projects answered 401. Renew once and repeat.
            # The entity widening is part of the session, not of the client:
            # a renewed session that skipped it would make every marker search
            # blind to other entities - dedup failing silently - so it is
            # re-applied before the original request is retried.
            self.init_session()
            if self._entity_root:
                self.set_active_entity_root()
            return self._request(
                method, path, params=params, json_body=json_body,
                headers=headers, authenticated=True, _renewed=True,
            )
        if code == "ERROR_RIGHT_MISSING":
            raise GlpiRightMissingError(messages.redact(str(payload)))
        if code == "ERROR_ITEMTYPE_NOT_FOUND":
            raise GlpiItemtypeNotFoundError(messages.redact(str(payload)))

        if response.status_code not in OK_STATUS_CODES:
            detail = payload if payload is not None else response.text[:500]
            raise GlpiError(
                messages.redact(
                    messages.HTTP_ERROR.format(
                        status=response.status_code,
                        method=method,
                        path=path,
                        detail=detail,
                    )
                )
            )

        return payload

    # -- preflight ---------------------------------------------------------

    def check_fields_plugin_rights(self) -> None:
        """Spec 9.0 step 2. Raises GlpiRightMissingError when the profile lacks
        read/write access to the Fields plugin."""
        self._request("GET", "/PluginFieldsField", params={"range": "0-0"})

    def can_write_projecttask_containers(self) -> bool | None:
        """Whether the API profile may insert a container row on a ProjectTask.

        `GET /PluginFieldsField` above only proves READ access, which is why the
        container-26 failure of 2026-08-07 slipped past preflight: the plugin
        checks the HOST itemtype's plain UPDATE bit when inserting the row, and
        the profile had it for `project` but not for `projecttask`. See the
        GLPI_RIGHT_UPDATE block in config/settings.py for the full diagnosis.

        Read-only - the right cannot be probed with a real write during a
        dry-run. Returns None when the answer is unknown (endpoint unavailable,
        key absent, non-numeric value): an unknown is never reported as a
        missing right, in keeping with resolve/ returning None on a miss rather
        than inventing an answer.
        """
        try:
            payload = self._request("GET", "/getActiveProfile")
        except ApiError:
            return None

        profile = payload.get("active_profile", payload) if isinstance(payload, dict) else None
        if not isinstance(profile, dict):
            return None

        try:
            right = int(profile[GLPI_RIGHTNAME_PROJECTTASK])
        except (KeyError, TypeError, ValueError):
            return None
        return bool(right & GLPI_RIGHT_UPDATE)

    # -- dropdown dictionaries (spec 6.3) ----------------------------------

    @staticmethod
    def _lookup_key(value: str) -> str:
        """Normalise for comparison: strip + case-insensitive, per spec 6.3."""
        return " ".join(str(value).split()).casefold()

    def load_dropdown(self, itemtype: str) -> dict[str, int]:
        """Fetch a whole dictionary in one call and cache it by normalised name.

        The GLPI API reported these itemtypes in two capitalisations
        ('...fielddropdown' in `links`, '...fieldDropdown' in
        `listSearchOptions`). We use the lowercase form and fall back to the
        capitalised one on ERROR_ITEMTYPE_NOT_FOUND (spec 6.3, DO WERYFIKACJI).
        """
        if itemtype in self._dropdown_cache:
            return self._dropdown_cache[itemtype]

        try:
            rows = self._request(
                "GET", f"/{itemtype}", params={"range": DROPDOWN_FETCH_RANGE}
            )
        except GlpiItemtypeNotFoundError:
            alternative = self._capitalised_dropdown_itemtype(itemtype)
            if alternative == itemtype:
                raise
            rows = self._request(
                "GET", f"/{alternative}", params={"range": DROPDOWN_FETCH_RANGE}
            )

        entries: dict[str, int] = {}
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            row_id = row.get("id")
            if row_id is None:
                continue
            for key in ("name", "completename"):
                value = row.get(key)
                if value:
                    entries.setdefault(self._lookup_key(value), int(row_id))

        self._dropdown_cache[itemtype] = entries
        return entries

    @staticmethod
    def _capitalised_dropdown_itemtype(itemtype: str) -> str:
        suffix = "fielddropdown"
        if itemtype.endswith(suffix):
            return itemtype[: -len(suffix)] + "fieldDropdown"
        return itemtype

    def resolve_dropdown(self, itemtype: str, value: str) -> int | None:
        """Name -> id. Returns None when there is no match.

        Policy (closed decision, spec 6.3): no match means skip the field and
        warn. NEVER create a new dictionary entry automatically.
        """
        if not value:
            return None
        return self.load_dropdown(itemtype).get(self._lookup_key(value))

    def dropdown_cache_size(self, itemtype: str) -> int:
        return len(self._dropdown_cache.get(itemtype, {}))

    # -- entities ----------------------------------------------------------

    def set_active_entity_root(self) -> None:
        """Widen the session to the whole entity tree, recursively.

        Required by BOTH halves of the entity feature, and the second one is the
        one that bites. Measured 2026-08-12: a fresh session is active in entity
        75 and sees exactly three entities (75, 76, 77), so

          - POST /Project with an entities_id outside that branch is refused;
          - and searching for the rdmfield marker CANNOT SEE a project filed in
            another entity. The same marker answered 1 hit root-recursive and
            0 hits from entity 75.

        The second point is why the caller treats a failure here as a hard stop:
        a narrowed session does not break dedup loudly, it breaks it silently and
        migrates a duplicate of every project that already exists elsewhere -
        including every project migrated before this feature, all of which sit
        in entity 75 while their client now points somewhere else.
        """
        self._request(
            "POST",
            "/changeActiveEntities",
            json_body={"entities_id": 0, "is_recursive": True},
        )
        self._entity_root = True

    def load_entities(self) -> dict[str, int]:
        """The whole entity tree, cached as {normalised completename: id}.

        Keyed on `completename` ("TIVIT > GRUPO ENEL > BRASIL > ENEL SP",
        verified 2026-08-12) rather than on `name`, because leaf names repeat
        across the tree - BRASIL alone appears under nine different groups.

        Needs `range` for the reason recorded on ENTITY_FETCH_RANGE: 98 rows,
        15 without it.
        """
        if self._entity_cache is not None:
            return self._entity_cache

        rows = self._request("GET", "/Entity", params={"range": ENTITY_FETCH_RANGE})
        entries: dict[str, int] = {}
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            row_id = row.get("id")
            completename = row.get("completename")
            if row_id is None or not completename:
                continue
            entries.setdefault(self._lookup_key(completename), int(row_id))

        self._entity_cache = entries
        return entries

    def resolve_entity(self, completename: str) -> int | None:
        """completename -> id. None when there is no such entity.

        Same policy as every other lookup here: never create, never guess.
        """
        if not completename:
            return None
        return self.load_entities().get(self._lookup_key(completename))

    # -- core objects ------------------------------------------------------

    def create_project(self, payload: dict) -> int:
        return self._create("/Project", payload)

    def create_project_task(self, payload: dict) -> int:
        return self._create("/ProjectTask", payload)

    def _create(self, path: str, payload: dict) -> int:
        response = self._request("POST", path, json_body={"input": payload})
        new_id = self._extract_id(response)
        if new_id is None:
            raise GlpiError(
                messages.redact(f"POST {path}: resposta sem id ({response})")
            )
        return new_id

    @staticmethod
    def _extract_id(response: Any) -> int | None:
        if isinstance(response, dict) and response.get("id") is not None:
            return int(response["id"])
        if isinstance(response, list):
            for item in response:
                if isinstance(item, dict) and item.get("id") is not None:
                    return int(item["id"])
        return None

    # -- plugin container rows ---------------------------------------------

    def get_container_rows(self, itemtype: str, items_id: int) -> list[dict]:
        """Rows of a plugin container already attached to a GLPI item.

        searchText in GLPI is a LIKE '%value%' match, so results are filtered
        for an exact items_id here.

        `full_range` for the reason on _search: the substring match means a
        project id of 127 also finds 1270..1279, and without a range GLPI
        answers with the first 15 rows only. Added 2026-09-10 - until then this
        was safe by arithmetic rather than by design (no five-digit project id
        exists yet on this instance), and write_additional_fields_row would
        have taken its INSERT branch on a miss, giving the project a SECOND
        container row and leaving the rdmfield marker on the wrong one.
        """
        rows = self._search(
            itemtype,
            {"searchText[items_id]": str(int(items_id))},
            full_range=True,
        )
        return [row for row in rows if str(row.get("items_id")) == str(int(items_id))]

    def project_tasks(self, project_id: int) -> list[dict]:
        """ProjectTask rows of one project, through the host sub-item route.

        BEST EFFORT, and callers must treat it as such. Measured 2026-08-27: a
        flat `GET /ProjectTask` answers 0 rows for this entire instance even
        though task 14141 reads back normally by id. An empty answer here is
        therefore NOT proof that the project has no tasks, only that this route
        could not enumerate them.

        `range` is mandatory for the same reason as in notepad_rows: without it
        GLPI returns the first 15 rows only.
        """
        try:
            payload = self._request(
                "GET",
                f"/Project/{int(project_id)}/ProjectTask",
                params={"range": SEARCH_FETCH_RANGE},
            )
        except GlpiError as exc:
            # A project with no tasks answers 400/404 in some versions.
            if "ERROR_GLPI_SEARCH" in str(exc) or "404" in str(exc):
                return []
            raise
        if isinstance(payload, list):
            return [row for row in payload if isinstance(row, dict)]
        return []

    def find_by_rdmfield(self, issue_id: int) -> list[dict]:
        """Deduplication lookup (spec 9.1).

        Exact-match filtering matters: searchText is a substring match, so
        rdmfield=2023 would otherwise also match the migrated issue 20238.

        `full_range` is NOT optional, and this is the read where truncation
        costs the most. Without an explicit `range` GLPI answers with the first
        15 rows only (the trap measured 2026-08-10 on project 1277). Because
        the match is a substring one, marker 1240 also matches 11240 and
        12400-12409: on a container-15 table growing towards 5627 rows the
        exact row can sit outside that 15-row window, check_already_migrated
        returns None and the project is migrated a second time.

        Searches every container in MARKER_SOURCES - the current one and the
        inactive container 17 that holds the markers of projects migrated
        before 2026-11-12. Each returned row is a copy carrying
        `_marker_itemtype`, so a caller that deletes it (reset_migration.py)
        deletes it from the container it actually came from.
        """
        wanted = str(int(issue_id))
        found: list[dict] = []
        for itemtype, column in MARKER_SOURCES:
            rows = self._search(
                itemtype,
                {f"searchText[{column}]": wanted},
                full_range=True,
            )
            found.extend(
                {**row, "_marker_itemtype": itemtype}
                for row in rows
                if str(row.get(column, "")).strip() == wanted
            )
        return found

    def _search(self, itemtype: str, params: dict, full_range: bool = False) -> list[dict]:
        """GLPI list search. `full_range` lifts the server's default page size.

        TRAP, measured 2026-08-10 on project 1277: without an explicit `range`
        GLPI returns only the first **15** rows. The project had 19 documents
        and the read-back reported 15, which would make _ensure_link believe the
        last four were unlinked and post duplicates GLPI then refuses - a
        failure that looks like a rights problem and is not one.
        """
        if full_range:
            params = {**params, "range": SEARCH_FETCH_RANGE}
        try:
            payload = self._request("GET", f"/{itemtype}", params=params)
        except GlpiError as exc:
            # GLPI answers 400/404 for "no results" in some versions; that is
            # an empty result set, not a failure.
            if "ERROR_GLPI_SEARCH" in str(exc) or "404" in str(exc):
                return []
            raise
        if isinstance(payload, list):
            return [row for row in payload if isinstance(row, dict)]
        return []

    def iter_all_rows(self, itemtype: str, page_size: int = 200) -> list[dict]:
        """Every row of an itemtype, following the pages to the end.

        TRAP: `_search(full_range=True)` pins `range` to SEARCH_FETCH_RANGE
        ("0-999"), which is a ceiling, not a page loop. GLPI held 930
        container-15 rows on 2026-08-27 - close enough that one more import
        would have truncated the read in silence. A truncated read here does not
        raise; it makes the batch believe the rows past the cap were never
        migrated, and migrate them a second time.
        """
        rows: list[dict] = []
        start = 0
        while True:
            try:
                page = self._request(
                    "GET",
                    f"/{itemtype}",
                    params={"range": f"{start}-{start + page_size - 1}"},
                )
            except GlpiError as exc:
                # Same convention as _search: GLPI answers 400/404 for an empty
                # result set in some versions.
                if "ERROR_GLPI_SEARCH" in str(exc) or "404" in str(exc):
                    break
                raise
            if not isinstance(page, list) or not page:
                break
            rows.extend(page)
            if len(page) < page_size:
                break
            # Advance by rows received, not requested: if GLPI ignores the
            # range header and returns more than page_size rows, we must skip
            # them on the next iteration to avoid an infinite loop of duplicates.
            start += len(page)
        return rows

    def get_item(self, itemtype: str, item_id: int) -> dict | None:
        """One item, or None when it no longer exists.

        Used by reset_migration.py to tell an orphaned `rdmfield` marker from a
        live one: a container row survives the project it was attached to, so
        "the marker exists" does not mean "the project exists". A deleted item
        answers 404 or ERROR_ITEM_NOT_FOUND - both mean absent, not broken.
        Note a project in the GLPI trash still answers here, with is_deleted 1.
        """
        try:
            payload = self._request("GET", f"/{itemtype}/{int(item_id)}")
        except GlpiError as exc:
            if "ERROR_ITEM_NOT_FOUND" in str(exc) or "404" in str(exc):
                return None
            raise
        return payload if isinstance(payload, dict) else None

    def delete_item(self, itemtype: str, item_id: int, force_purge: bool = True) -> None:
        """Delete one item. The only destructive call in this client.

        Written for reset_migration.py and called there on plugin container rows
        only - never on a Project or a ProjectTask. force_purge skips the trash,
        which is what an orphaned container row needs: left in the bin its
        `rdmfield` value would still be found by find_by_rdmfield and keep
        blocking the migration.
        """
        body: dict[str, Any] = {"input": {"id": int(item_id)}}
        if force_purge:
            body["force_purge"] = True
        self._request("DELETE", f"/{itemtype}/{int(item_id)}", json_body=body)

    # -- documents (attachments) -------------------------------------------

    def can_create_documents(self) -> bool | None:
        """Whether the API profile may create a Document.

        Same shape and same caution as can_write_projecttask_containers: None
        means "could not tell", and an unknown is never reported as a missing
        right. Read live 2026-08-10 the profile answered document = 255.
        """
        try:
            payload = self._request("GET", "/getActiveProfile")
        except ApiError:
            return None

        profile = payload.get("active_profile", payload) if isinstance(payload, dict) else None
        if not isinstance(profile, dict):
            return None

        try:
            right = int(profile[GLPI_RIGHTNAME_DOCUMENT])
        except (KeyError, TypeError, ValueError):
            return None
        return bool(right & GLPI_RIGHT_CREATE)

    def load_document_types(self) -> set[str]:
        """Extensions GLPI accepts, from glpi_documenttypes. Cached.

        Used for a REPORT WARNING only. GLPI stores some `ext` values as
        patterns rather than plain strings, so a miss here can be a false alarm
        - the upload is attempted anyway and GLPI stays the authority. Verified
        2026-08-10: 76 rows, with .xlsb/.msg/.eml/.ods present and uploadable,
        which are exactly the ones RDM 16467 needs.
        """
        if self._document_types is not None:
            return self._document_types

        rows = self._request(
            "GET", "/DocumentType", params={"range": DOCUMENT_TYPE_FETCH_RANGE}
        )
        extensions: set[str] = set()
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            # is_uploadable 0 means the type exists but the upload form refuses
            # it, which for our purposes is the same as absent.
            if not int(row.get("is_uploadable") or 0):
                continue
            ext = str(row.get("ext") or "").strip().lower()
            if ext:
                extensions.add(ext)
        self._document_types = extensions
        return extensions

    def document_type_extensions(self) -> set[str] | None:
        """The cached extension set, or None when preflight could not load it."""
        return self._document_types

    def find_document_by_marker(self, attachment_id: int) -> list[dict]:
        """Documents carrying the migration marker for one Redmine attachment.

        The document twin of find_by_rdmfield, and it needs the same defence
        TWICE over - the exact-marker filter, and the range.

        searchText is a LIKE '%value%' match, so `rdmattachment:2931` would also
        match `rdmattachment:29314`. Results are filtered for an exact marker,
        delimited by the line break the comment is built with.

        `full_range` was missing here until 2026-09-10 while its twin had it,
        and this is the read where the omission costs real data. Measured: a
        three-digit attachment id has 180 substring collisions in the id range
        1..40000, so the exact document sits far outside the 15 rows GLPI
        returns without a range. The lookup then answers "no such document",
        `_migrate_one_attachment` falls through to the upload branch and the
        file is stored a SECOND time - which is exactly the guarantee this
        marker exists to provide: losing migration.db must not duplicate files.
        Redmine's attachment ids run from 2011 onward, so the short, low ids
        belong to the oldest issues of the Telecom backlog, not to a
        hypothetical.
        """
        marker = f"{DOCUMENT_MARKER_PREFIX}{int(attachment_id)}"
        rows = self._search(
            ITEMTYPE_DOCUMENT, {"searchText[comment]": marker}, full_range=True
        )
        return [row for row in rows if _has_exact_marker(row.get("comment"), marker)]

    def upload_document(
        self, path, name: str, comment: str, entities_id: int | None = None
    ) -> int:
        """POST /Document with the file itself. Returns the new document id.

        The legacy API takes an upload as multipart/form-data with a JSON
        manifest beside the bytes:

            uploadManifest = {"input": {"name": ..., "_filename": ["file.pdf"]}}
            filename[0]    = <the bytes>

        `_filename` must repeat the name of the uploaded part - GLPI matches the
        two to find the file.

        TRAP: this client sets Content-Type: application/json on the session
        (see __init__). requests only computes the multipart boundary when the
        header is absent, so it has to be cleared for THIS request - otherwise
        GLPI receives a body it cannot parse and reports an empty upload. That
        is why uploads do not go through _request().

        `entities_id` MUST be the entity of the item this document will be
        linked to. Diagnosed 2026-08-12 on RDM 20438 -> project 1285: the
        document is otherwise filed in the session's ACTIVE entity, which
        preflight now sets to 0 (root), with is_recursive=0 - and then every
        POST /Document_Item is refused with

            ERROR_GLPI_ADD "Você não tem permissão para executar essa ação."

        which reads exactly like the rights problem of 2026-08-07 and is not
        one. All four files uploaded fine and none could be linked; the project
        ended up with an empty Documentos tab. Before entities became a thing
        this could not happen: session, project and document all sat in 75.

        None keeps the old behaviour (the session's entity) for callers that
        have no host entity to offer.
        """
        file_path = Path(path)
        manifest_input = {
            "name": name,
            "comment": comment,
            "_filename": [file_path.name],
        }
        if entities_id is not None:
            manifest_input["entities_id"] = int(entities_id)
        manifest = {"input": manifest_input}

        with file_path.open("rb") as handle:
            files = {
                "uploadManifest": (
                    None,
                    json.dumps(manifest, ensure_ascii=False),
                    "application/json",
                ),
                "filename[0]": (file_path.name, handle, "application/octet-stream"),
            }
            payload = self._upload("/Document", files)

        new_id = self._extract_id(payload)
        if new_id is None:
            raise GlpiError(
                messages.redact(f"POST /Document: resposta sem id ({payload})")
            )
        return new_id

    def link_document(self, document_id: int, itemtype: str, items_id: int) -> int:
        """Attach an existing Document to an item (the "Documentos" tab).

        Done as an explicit POST /Document_Item rather than by passing
        itemtype/items_id in the upload input: the result is deterministic, and
        the same call re-links a document that already exists in GLPI - the
        deduplication path, where there is nothing to upload.

        Three hosts are in use: `Project`, `ProjectTask`, and - since
        2026-08-11 - `Notepad`, which is how a file attached to a note is
        stored. Verified live that day against a throwaway Notepad row: GLPI
        accepted the flat payload below and filled `entities_id` itself (75).
        Note that `Notepad` is absent from `CFG_GLPI['document_types']`; that
        list governs the "Documentos" TAB, not the ability to hold a document.
        """
        return self._create(
            f"/{ITEMTYPE_DOCUMENT_ITEM}",
            {
                "documents_id": int(document_id),
                "itemtype": itemtype,
                "items_id": int(items_id),
            },
        )

    def document_links(self, itemtype: str, items_id: int) -> list[dict]:
        """Document_Item rows already attached to one item.

        searchText is a substring match on both fields here, so the rows are
        filtered for exact equality - `items_id=1` would otherwise match 1265.
        """
        rows = self._search(
            ITEMTYPE_DOCUMENT_ITEM,
            {
                "searchText[itemtype]": itemtype,
                "searchText[items_id]": str(int(items_id)),
            },
            full_range=True,
        )
        return [
            row
            for row in rows
            if str(row.get("items_id")) == str(int(items_id))
            and str(row.get("itemtype")) == itemtype
        ]

    # -- notes ("Notas" tab, glpi_notepads) --------------------------------

    def notepad_rows(self, itemtype: str, items_id: int) -> list[dict]:
        """Notepad rows already attached to one item.

        Read through the host's sub-item route (`GET /Project/12/Notepad`)
        rather than a searchText on /Notepad: the sub-item route scopes the
        answer to the item by construction, so there is nothing to filter for
        exact equality afterwards.

        `range` is NOT optional. Same trap as document_links, measured
        2026-08-10: a GLPI list GET returns only the first 15 rows without it,
        so an item with more than fifteen notes would look like it had fifteen
        and a re-run would duplicate everything past that.
        """
        try:
            payload = self._request(
                "GET",
                f"/{itemtype}/{int(items_id)}/{ITEMTYPE_NOTEPAD}",
                params={"range": SEARCH_FETCH_RANGE},
            )
        except GlpiError as exc:
            # An item with no notes answers 400/404 in some versions. That is an
            # empty tab, not a failure.
            if "ERROR_GLPI_SEARCH" in str(exc) or "404" in str(exc):
                return []
            raise
        if isinstance(payload, list):
            return [row for row in payload if isinstance(row, dict)]
        return []

    def find_notepad_by_marker(
        self, itemtype: str, items_id: int, journal_id: int
    ) -> dict | None:
        """The Notepad row on this item carrying `rdmnote:<journal id>`.

        The twin of find_document_by_marker, with one deliberate difference: it
        is scoped to a single host item. A Notepad row cannot exist without its
        host, so "already migrated" can only ever mean "already on this item" -
        there is no orphan case to search the whole instance for.
        """
        return self.find_notepad_with_marker(
            itemtype, items_id, f"{NOTE_MARKER_PREFIX}{int(journal_id)}"
        )

    def find_notepad_with_marker(
        self, itemtype: str, items_id: int, marker: str
    ) -> dict | None:
        """The Notepad row on this item whose content has `marker` as a line."""
        for row in self.notepad_rows(itemtype, items_id):
            if _has_exact_marker(row.get("content"), marker):
                return row
        return None

    def create_notepad(self, itemtype: str, items_id: int, content: str) -> int:
        """Add one row to an item's "Notas" tab.

        Verified live 2026-08-11 (GLPI 11.0.6): the flat POST /Notepad with
        itemtype/items_id in the input is accepted for BOTH hosts - row 4 on
        Project 1277 and row 5 on ProjectTask 14107, each read back through
        notepad_rows and purged again. No right beyond the host's own was
        needed; `getActiveProfile` has no `notepad` key at all, so unlike
        container 26 this needs no grant.
        """
        return self._create(
            f"/{ITEMTYPE_NOTEPAD}",
            {
                "itemtype": itemtype,
                "items_id": int(items_id),
                "content": content,
            },
        )

    def _upload(self, path: str, files: dict) -> Any:
        """Multipart POST. See upload_document for why this bypasses _request."""
        url = f"{self._base_url}{path}"
        headers = self._auth_headers()
        # None removes the session-level application/json so requests can set
        # multipart/form-data with its own boundary.
        headers["Content-Type"] = None

        try:
            response = self._http.post(
                url, files=files, headers=headers, timeout=self._timeout
            )
        except requests.RequestException as exc:
            raise GlpiError(
                messages.redact(
                    messages.CONNECTION_ERROR.format(system="GLPI", detail=exc)
                )
            ) from exc

        try:
            payload = response.json()
        except ValueError:
            payload = None

        if _error_code(payload) == "ERROR_RIGHT_MISSING":
            raise GlpiRightMissingError(messages.redact(str(payload)))

        if response.status_code not in OK_STATUS_CODES:
            detail = payload if payload is not None else response.text[:500]
            raise GlpiError(
                messages.redact(
                    messages.HTTP_ERROR.format(
                        status=response.status_code,
                        method="POST",
                        path=path,
                        detail=detail,
                    )
                )
            )
        return payload

    def create_container_row(self, itemtype: str, payload: dict) -> int:
        return self._create(f"/{itemtype}", payload)

    def update_container_row(self, itemtype: str, row_id: int, payload: dict) -> None:
        body = dict(payload)
        body["id"] = int(row_id)
        self._request("PUT", f"/{itemtype}/{int(row_id)}", json_body={"input": body})

    def fill_container_via_host(
        self,
        host_itemtype: str,
        host_id: int,
        container_id: int,
        container_itemtype: str,
        values: dict,
    ) -> int:
        """Fill the container row the plugin created, the way GLPI's form does.

        Measured 2026-11-18 on production. A direct `PUT` on a "tab"
        container's row is refused ("Você não tem permissão") even though the
        plugin's per-container right for Super-Admin is 4 - the highest value
        the plugin's own profile screen ever stores (382 rows read: only 0, 1
        and 4 exist). What works is what the UI does: update the HOST item with
        the container fields plus `c_id`, and the plugin's update hook writes
        the row. Proven on ProjectTask 14094: `PUT /ProjectTask/14094` with
        `c_id: 18` filled all 11 Faturamento values of row 78, created no
        second row, and left container 15 untouched. It rides on the host
        item's own right (`project` / `projecttask` = 1151).

        The answer to that PUT is `{"<id>": true}` whatever the plugin did, so
        the row is READ BACK and compared; a row that still lacks a planned
        value raises GlpiError, which apply turns into its usual degradation.
        """
        body = dict(values)
        body.update({"id": int(host_id), "c_id": int(container_id)})
        self._request(
            "PUT", f"/{host_itemtype}/{int(host_id)}", json_body={"input": body}
        )
        rows = self.get_container_rows(container_itemtype, host_id)
        if not rows or not _row_holds(rows[0], values):
            # One re-read before calling it a failure. 2026-11-20, RDM 3594 ->
            # task 17582: the read-back missed the row once, under load, and
            # the same write succeeded unchanged on a retry minutes later.
            time.sleep(FILL_READBACK_PAUSE_SECONDS)
            rows = self.get_container_rows(container_itemtype, host_id)
        if not rows or not _row_holds(rows[0], values):
            missing = sorted(
                k for k, v in values.items()
                if not rows or str(rows[0].get(k) if rows[0].get(k) is not None else "").strip()
                != str(v if v is not None else "").strip()
            )
            raise GlpiError(
                f"PUT /{host_itemtype}/{int(host_id)} (c_id {container_id}) foi aceito, "
                f"mas a linha do container não recebeu: {', '.join(missing)}"
            )
        return int(rows[0]["id"])

    def write_additional_fields_row(self, project_id: int, values: dict) -> int:
        """The project container row - one per project (spec 6.1).

        After POST /Project the plugin has normally created the row itself,
        filled from the POST input (project_create_payload sends every
        container value). Three cases:

        - the row already holds every planned value: nothing to write. This is
          the normal case on container 23 since 2026-11-18;
        - the row exists but lacks something: fill it through the Project with
          `c_id` (see fill_container_via_host - a direct PUT on the row is
          refused on production);
        - no row: POST one.
        """
        existing = self.get_container_rows(ITEMTYPE_ADDITIONAL_FIELDS, project_id)
        if existing:
            if _row_holds(existing[0], values):
                return int(existing[0]["id"])
            return self.fill_container_via_host(
                "Project", project_id, CONTAINER_ID_ADDITIONAL_FIELDS,
                ITEMTYPE_ADDITIONAL_FIELDS, values,
            )
        payload = dict(values)
        payload.update(
            {
                "items_id": int(project_id),
                "itemtype": "Project",
                "plugin_fields_containers_id": CONTAINER_ID_ADDITIONAL_FIELDS,
            }
        )
        return self.create_container_row(ITEMTYPE_ADDITIONAL_FIELDS, payload)

    def create_faturamento_row(self, task_id: int, values: dict) -> int:
        """The Faturamento tab row - "tab" type, one per Faturamento task.

        CHANGED 2026-11-18 (RDM 20438 -> task 14094): on production the plugin
        creates an EMPTY row itself when the ProjectTask is added (row 78;
        container 15 got one too). A second POST for the same task is refused
        with the misleading "Você não tem permissão", and so is a direct PUT on
        the row; the row is filled through the task with `c_id` instead (see
        fill_container_via_host). The POST branch stays for an instance whose
        plugin does not pre-create rows.

        A "tab" container's mandatory flags never refuse this write (plugin
        source 1.24.3); a missing value only leaves the row incomplete, and the
        dry-run report says so.
        """
        existing = self.get_container_rows(ITEMTYPE_FATURAMENTO, task_id)
        if existing and _row_holds(existing[0], values):
            return int(existing[0]["id"])
        # Through the host FIRST, row or no row. Measured 2026-11-20: overnight
        # the plugin stopped pre-creating the empty row for new ProjectTasks
        # (every task after 17084, ours and other users' alike), so the code
        # fell through to the POST below and production refused all 61
        # Faturamento rows of the resumed batch 7. The same PUT /ProjectTask
        # with `c_id` CREATES the row when there is none - proven on task
        # 17147 -> row 3069, all 11 values - exactly as the GLPI form does.
        # fill_container_via_host reads the row back, so a PUT that did
        # nothing still raises; only then is the POST tried.
        try:
            return self.fill_container_via_host(
                "ProjectTask", task_id, CONTAINER_ID_FATURAMENTO,
                ITEMTYPE_FATURAMENTO, values,
            )
        except GlpiError:
            if existing:
                raise
        payload = dict(values)
        payload.update(
            {
                "items_id": int(task_id),
                "itemtype": "ProjectTask",
                "plugin_fields_containers_id": CONTAINER_ID_FATURAMENTO,
            }
        )
        return self.create_container_row(ITEMTYPE_FATURAMENTO, payload)
