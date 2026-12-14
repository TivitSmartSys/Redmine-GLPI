"""CLI entry point: migrate one Redmine issue tree into GLPI.

Dry-run is the default. Nothing is written to GLPI without the explicit --apply
flag and an interactive confirmation shown after the full plan report
(spec section 9.2, rule 6).

STAGE 1: API clients + preflight only. The migration logic follows in the next
stage, per the agreed work order.
"""

from __future__ import annotations

import argparse
import sys
import time
import tempfile
from pathlib import Path

# Allow `python main.py` from the project root without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from clients.errors import ApiError, GlpiRightMissingError  # noqa: E402
from clients.glpi import GlpiClient  # noqa: E402
from clients.redmine import RedmineClient  # noqa: E402
from config.settings import (  # noqa: E402
    DEFAULT_DB_PATH,
    DOCUMENT_MARKER_PREFIX,
    IN_SCOPE_ROOT_TRACKERS,
    ITEMTYPE_DOCUMENT,
    ITEMTYPE_FATURAMENTO,
    ITEMTYPE_NOTEPAD,
    NOTE_MARKER_PREFIX,
    SHARED_FATURAMENTO_MARKER_PREFIX,
    ConfigError,
    load_settings,
    load_yaml,
)
from report import messages  # noqa: E402
from report.reporter import (  # noqa: E402
    PlannedFaturamento,
    PlannedTask,
    ProjectPlan,
    Reporter,
    SkippedChild,
)
from resolve.dropdowns import DropdownResolver  # noqa: E402
from resolve.entities import EntityResolver  # noqa: E402
from resolve.status import StatusResolver  # noqa: E402
from resolve.users import UserResolver  # noqa: E402
from store.db import STATUS_OK, MigrationStore  # noqa: E402
from transform.attachments import (  # noqa: E402
    AttachmentOutcome,
    plan_attachments,
)
from transform.faturamento import discover_from_relations  # noqa: E402
from transform.mapper import Mapper  # noqa: E402
from transform.notes import NoteOutcome, plan_notes  # noqa: E402
from transform.tree import Disposition, plan_tree  # noqa: E402

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_CONFIG = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="main.py",
        description=messages.CLI_DESCRIPTION,
    )
    parser.add_argument("--issue", type=int, required=True, help=messages.CLI_HELP_ISSUE)
    parser.add_argument("--apply", action="store_true", help=messages.CLI_HELP_APPLY)
    # Non-interactive confirmation. Dry-run stays the default and writing still
    # needs an explicit flag - this only replaces the typed "sim" for pipelines
    # where stdin is not a terminal.
    parser.add_argument("--yes", action="store_true", help=messages.CLI_HELP_YES)
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help=messages.CLI_HELP_DB)
    parser.add_argument("--report", default=None, help=messages.CLI_HELP_REPORT)
    # Attachments migrate by default: a project without its files is not the
    # migration anyone asked for. The flag exists for a quick run or a flaky
    # network - the files still appear in report section 8, marked as skipped.
    parser.add_argument(
        "--skip-attachments",
        action="store_true",
        help=messages.CLI_HELP_SKIP_ATTACHMENTS,
    )
    # Notes follow the same rule as attachments: migrated by default, because a
    # project without its history is not the migration anyone asked for.
    parser.add_argument(
        "--skip-notes",
        action="store_true",
        help=messages.CLI_HELP_SKIP_NOTES,
    )
    return parser


def dropdown_itemtypes(mapping: dict) -> list[str]:
    """Every dictionary itemtype referenced by mapping.yml.

    Derived from the mapping so preflight loads exactly one dictionary per
    itemtype (spec 9.0 step 3: one call per dictionary, not per field).
    """
    itemtypes: list[str] = []
    for section in ("container15", "container26", "project_core", "task_core"):
        for entry in mapping.get(section) or []:
            if entry.get("transform") != "dropdown":
                continue
            itemtype = entry.get("itemtype")
            if itemtype and itemtype not in itemtypes:
                itemtypes.append(itemtype)
    return itemtypes


def run_preflight(
    glpi: GlpiClient,
    redmine: RedmineClient,
    mapping: dict,
    issue_id: int | None = None,
) -> bool:
    """Spec section 9.0. Returns False when the migration must not continue.

    The session is already open here (GlpiClient is used as a context manager),
    which is step 1 of the preflight.
    """
    print(messages.PREFLIGHT_HEADER)
    print(messages.PREFLIGHT_SESSION_OK)

    # Step 1b - widen the session to the whole entity tree (opened 2026-08-12).
    # A HARD STOP, unlike the two warnings further down, and for a reason that
    # is not about this project's own fields: a session restricted to its own
    # branch cannot SEE a project filed in another entity, so check_already_
    # migrated would answer "not migrated" for projects that exist and the run
    # would duplicate them. Measured: the same marker gives 1 hit root-recursive
    # and 0 hits from entity 75.
    try:
        glpi.set_active_entity_root()
        entity_count = len(glpi.load_entities())
    except ApiError as exc:
        print(
            messages.PREFLIGHT_ENTITY_SESSION_FAILED.format(
                detail=messages.redact(exc)
            )
        )
        return False
    print(messages.PREFLIGHT_ENTITY_SESSION_OK.format(count=entity_count))

    # Step 1c - the client -> entity map, plus the id cross-check. The check is
    # a warning: resolution goes by name, so a differing id only means this is
    # not the instance the spreadsheet was written against.
    entity_resolver = EntityResolver(glpi)
    print(
        messages.PREFLIGHT_ENTITY_MAP_OK.format(
            entities=entity_resolver.entity_count,
            clients=entity_resolver.client_count,
        )
    )
    mismatches = entity_resolver.crosscheck_ids()
    if mismatches:
        print(messages.PREFLIGHT_ENTITY_ID_MISMATCH.format(count=len(mismatches)))
        for item in mismatches:
            print(
                messages.PREFLIGHT_ENTITY_ID_MISMATCH_LINE.format(
                    completename=item.completename,
                    id_teste=item.id_teste,
                    resolved=item.resolved if item.resolved is not None else "—",
                )
            )
        print(messages.PREFLIGHT_ENTITY_ID_MISMATCH_HINT)

    # Step 2 - Fields plugin rights. A missing right is a hard stop: without it
    # we would create projects with silently empty additional fields.
    try:
        glpi.check_fields_plugin_rights()
    except GlpiRightMissingError:
        print(messages.PREFLIGHT_FIELDS_RIGHTS_MISSING)
        return False
    except ApiError as exc:
        print(messages.PREFLIGHT_FIELDS_CHECK_FAILED.format(detail=messages.redact(exc)))
        return False
    print(messages.PREFLIGHT_FIELDS_RIGHTS_OK)

    # Step 2b - the read above only proves READ access to the plugin. Writing a
    # container row on a ProjectTask needs UPDATE on `projecttask` as well, and
    # on 2026-08-07 the profile had it for `project` but not for `projecttask`,
    # so every container-26 row was refused after the tasks had been created.
    # Deliberately a warning, not a stop: only the Faturamento tab is lost, the
    # tasks are created and apply already degrades gracefully. None means the
    # right could not be read - stay silent rather than warn on a guess.
    projecttask_right = glpi.can_write_projecttask_containers()
    if projecttask_right is False:
        print(messages.PREFLIGHT_PROJECTTASK_RIGHT_MISSING)
    elif projecttask_right:
        print(messages.PREFLIGHT_PROJECTTASK_RIGHT_OK)

    # Step 3 - preload and cache every dropdown dictionary.
    itemtypes = dropdown_itemtypes(mapping)
    print(messages.PREFLIGHT_DROPDOWNS_LOADING.format(count=len(itemtypes)))
    empty: list[str] = []
    for itemtype in itemtypes:
        try:
            entries = glpi.load_dropdown(itemtype)
        except ApiError as exc:
            # A missing dictionary is not fatal: the fields depending on it are
            # skipped with a warning (spec 6.3), never guessed.
            print(
                messages.PREFLIGHT_DROPDOWN_FAILED.format(
                    itemtype=itemtype, detail=messages.redact(exc)
                )
            )
            continue
        if entries:
            print(
                messages.PREFLIGHT_DROPDOWN_OK.format(itemtype=itemtype, count=len(entries))
            )
        else:
            # Verified 2026-07-29: 9 of the 12 dictionaries are empty on the
            # live instance. An empty dictionary silently costs every value of
            # that field, so it is surfaced here rather than only per project.
            empty.append(itemtype)
            print(messages.PREFLIGHT_DROPDOWN_EMPTY.format(itemtype=itemtype))
    if empty:
        print(
            messages.PREFLIGHT_DROPDOWNS_EMPTY_SUMMARY.format(
                count=len(empty), total=len(itemtypes), names=", ".join(empty)
            )
        )

    # Step 4 - documents. Both checks WARN and never abort: a project whose
    # files fail to upload is still a correct project, the same reasoning as
    # step 2b. The right is read, not probed with a write, so None ("could not
    # tell") stays silent rather than warning on a guess.
    document_right = glpi.can_create_documents()
    if document_right is False:
        print(messages.PREFLIGHT_DOCUMENT_RIGHT_MISSING)

    try:
        extensions = glpi.load_document_types()
    except ApiError as exc:
        # Only costs the report warning about unknown extensions; the upload
        # itself is unaffected, and GLPI remains the authority on what it takes.
        print(
            messages.PREFLIGHT_DOCUMENT_TYPES_FAILED.format(detail=messages.redact(exc))
        )
    else:
        print(messages.PREFLIGHT_DOCUMENT_TYPES_OK.format(count=len(extensions)))

    # Redmine reachability, checked against the issue actually requested, and
    # the ROOT's scope (added 2026-08-19) which rides on that same GET rather
    # than making one of its own. Both are guarded on `issue_id` because a
    # batch caller has no single issue to check here - it runs preflight ONCE
    # for the whole batch, before any root is chosen. That is safe: every id
    # `pending_roots` yields already belongs to an in-scope root tracker by
    # construction (`REDMINE_PROJECTS`), and reachability is proven moments
    # later by the very first read `pending_roots` itself performs. A scope
    # refusal must not hide a broken session or a missing right, which is why
    # this stays the LAST preflight step for the single-issue path too.
    if issue_id is not None:
        try:
            root_issue = redmine.fetch_issue(issue_id, include=())
        except ApiError as exc:
            print(messages.PREFLIGHT_REDMINE_FAILED.format(detail=messages.redact(exc)))
            return False
        print(messages.PREFLIGHT_REDMINE_OK.format(issue_id=issue_id))

        rejection = root_tracker_rejection(root_issue)
        if rejection:
            print(rejection)
            return False

    print(messages.PREFLIGHT_PASSED)
    return True


def root_tracker_rejection(issue: dict) -> str | None:
    """None when this issue may start a migration, else the PT-BR refusal.

    Scope used to be policed for children only - `transform.tree` skips a child
    whose tracker is out of scope - while the root became a Project whatever it
    was, because `_classify` returns PROJECT for the root before it looks at the
    tracker at all. IN_SCOPE_ROOT_TRACKERS existed and was read by nothing but
    the web UI.

    A separate function rather than four lines inline: this is the one piece of
    preflight that is pure, and the difference between "root tracker" and "task
    tracker" is exactly the kind of rule that gets flattened by a later reader
    who sees 40 in one set and assumes it belongs in both.
    """
    tracker = issue.get("tracker") or {}
    tracker_id = tracker.get("id")
    if tracker_id in IN_SCOPE_ROOT_TRACKERS:
        return None
    return messages.PREFLIGHT_ROOT_TRACKER_OUT_OF_SCOPE.format(
        issue_id=issue.get("id"),
        tracker_id=tracker_id if tracker_id is not None else "—",
        tracker_name=tracker.get("name") or "",
        allowed=", ".join(str(item) for item in sorted(IN_SCOPE_ROOT_TRACKERS)),
    )


def build_project_plan(
    glpi: GlpiClient,
    redmine: RedmineClient,
    mapping: dict,
    issue_id: int,
    skip_attachments: bool = False,
    skip_notes: bool = False,
) -> ProjectPlan:
    """Read the whole tree and map it into a GLPI plan. Writes nothing."""
    tree = redmine.fetch_tree(issue_id)
    root_issue = tree.root.issue

    mapper = Mapper(
        mapping=mapping,
        status_resolver=StatusResolver(),
        user_resolver=UserResolver(),
        dropdown_resolver=DropdownResolver(glpi),
        entity_resolver=EntityResolver(glpi),
    )
    core, container15 = mapper.map_project(root_issue)

    tree_plan = plan_tree(tree.root)
    tasks: list[PlannedTask] = []
    faturamento: list[PlannedFaturamento] = []
    skipped: list[SkippedChild] = []

    for planned in tree_plan.nodes:
        if planned.disposition is Disposition.PROJECT:
            continue
        if planned.disposition is Disposition.TASK:
            tasks.append(
                PlannedTask(
                    issue=planned.node.issue,
                    result=mapper.map_task(planned.node.issue),
                    depth=planned.depth,
                    parent_redmine_id=planned.parent_redmine_id,
                )
            )
        elif planned.disposition is Disposition.FATURAMENTO:
            # A tracker-15 descendant becomes a ProjectTask of type Faturamento
            # on the ROOT project carrying a container-26 row - never a plain
            # task, and never nested under its Redmine parent (spec 6.5, step 2).
            fat_core, fat_container = mapper.map_faturamento(planned.node.issue)
            faturamento.append(
                PlannedFaturamento(
                    issue=planned.node.issue,
                    core=fat_core,
                    result=fat_container,
                    origin="child",
                )
            )
        else:
            skipped.append(
                SkippedChild(
                    issue_id=planned.issue_id,
                    tracker_id=planned.tracker_id,
                    tracker_name=planned.tracker_name,
                    subject=planned.subject,
                    reason=planned.reason,
                )
            )

    # Second Faturamento path: relations of the root issue (spec 6.5, step 1).
    #
    # The ids already classified above are excluded, because the two paths are
    # independent and can reach the same issue - a tracker-15 descendant of the
    # root that is also related to it. Without this it was appended twice and
    # apply wrote a second container row on the one ProjectTask (2026-09-10).
    discovery = discover_from_relations(
        redmine,
        root_issue,
        already_planned=[item.issue_id for item in faturamento],
    )
    for related_issue in discovery.issues:
        fat_core, fat_container = mapper.map_faturamento(related_issue)
        faturamento.append(
            PlannedFaturamento(
                issue=related_issue,
                core=fat_core,
                result=fat_container,
                origin="relation",
            )
        )

    # Attachments last: the host of every file is the disposition assigned
    # above, so this needs the finished tree plan and the relation discovery.
    # Only the RELATION-sourced Faturamento issues are passed - a tracker-15
    # descendant is already a node of tree_plan and would be counted twice.
    attachments = plan_attachments(
        tree_plan,
        faturamento_issues=discovery.issues,
        root_issue_id=int(root_issue["id"]),
        tree_failures=[*tree.failures, *discovery.failures],
        document_types=glpi.document_type_extensions(),
        skip=skip_attachments,
    )

    # Notes share the attachment host rule (transform.notes imports it rather
    # than repeating it), so they need exactly the same inputs.
    notes = plan_notes(
        tree_plan,
        faturamento_issues=discovery.issues,
        root_issue_id=int(root_issue["id"]),
        tree_failures=[*tree.failures, *discovery.failures],
        skip=skip_notes,
    )

    return ProjectPlan(
        issue=root_issue,
        core=core,
        container15=container15,
        never_write=mapper.never_write_records(),
        tasks=tasks,
        faturamento=faturamento,
        skipped_children=skipped,
        attachments=attachments,
        notes_planned=notes,
        ignored_relations=discovery.ignored_relations,
        tree_failures=[*tree.failures, *discovery.failures],
        tree_cycles=tree.cycles,
        tree_nodes=tree_plan.nodes,
    )


def check_already_migrated(glpi: GlpiClient, issue_id: int) -> int | None:
    """Spec 9.1: the rdmfield marker in GLPI is the authoritative dedup check.

    Redmine and GLPI ids are independent, so the marker - not the id - is what
    tells us a project was already migrated.
    """
    rows = glpi.find_by_rdmfield(issue_id)
    if not rows:
        return None
    return int(rows[0].get("items_id") or 0) or None


PROJECT_RECOVERY_ATTEMPTS = 3
PROJECT_RECOVERY_PAUSE_SECONDS = 10


def _recover_created_project(glpi: GlpiClient, issue_id: int) -> int | None:
    """The project a failed POST /Project may have created anyway, or None.

    Read by marker, a few times: the failure that makes this necessary is
    usually the network, and the lookup needs the network too.
    """
    for attempt in range(PROJECT_RECOVERY_ATTEMPTS):
        try:
            return check_already_migrated(glpi, issue_id)
        except ApiError:
            if attempt + 1 < PROJECT_RECOVERY_ATTEMPTS:
                time.sleep(PROJECT_RECOVERY_PAUSE_SECONDS)
    return None


def project_create_payload(plan: ProjectPlan) -> dict:
    """Input for POST /Project: the core columns AND the container-15 values.

    Container 15 is a Fields-plugin container of type "dom", i.e. its fields
    live on the Project's own form. The plugin therefore validates its
    mandatory columns inside the Project's add hook, reading them from the
    Project input - not from the container row we write afterwards. Posting the
    core columns alone makes GLPI reject the project itself with
        ERROR_GLPI_ADD "Alguns campos obrigatórios estão vazios :
        Gestão, Responsável Cliente, Despesa, Complexidade, Valor do Projeto"
    even when the plan holds all five values (verified live 2026-08-04: fields
    161, 162, 163, 164 and 189 of container 15 carry mandatory=1; they were not
    flagged mandatory when the first projects were migrated on 2026-07-30).

    Sending every container-15 value, not just the five mandatory ones, keeps
    this working if someone flags another column mandatory later. The plugin
    creates the container row from these values; write_additional_fields_row
    then finds that row and updates it, which is what fills in the columns the
    plugin skips - rdmfield, the dedup marker, among them (it is is_active 0).

    2026-11-12: the project container is now container 23, type "tab", and the
    "dom" container 17 is inactive. Nothing validates the merged values inside
    POST /Project any more and the row is written by
    write_additional_fields_row (create-or-update). The merge is kept: GLPI
    drops input keys that are not Project columns, and should the admin ever
    switch back to a "dom" container it is exactly what that needs.
    """
    payload = dict(plan.container15.payload)
    # Core columns win on any name clash: they are the ones GLPI's own Project
    # table understands.
    payload.update(plan.core.payload)
    return payload


def apply_plan(
    glpi: GlpiClient,
    plan: ProjectPlan,
    store: MigrationStore,
    redmine: RedmineClient | None = None,
) -> None:
    """Write the plan to GLPI. Raises ApiError when a hard step fails.

    The docstring used to promise a False return for a hard failure. There was
    none: the only `return` handed back True, and all three callers ignored it
    (2026-09-10). A hard failure has always left this function by raising, which
    is what `batch/runner.py` catches per item and what `main()` routes to
    CLI_RUN_FAILED. The soft failures - a refused container-26 row, a file that
    would not upload, a note GLPI rejected - deliberately do NOT raise; they set
    an outcome on their own record and the report counts them.

    Order is fixed by spec 9.2: project, then the container-15 row (always
    carrying rdmfield, even if every other field is empty), then the tasks
    parent-before-child, then the Faturamento tasks with their container-26
    rows (revised 2026-08-06 - these used to be container-25 rows on the
    project). Then the notes (step 5) and the attachments (step 6).

    Notes come BEFORE the files, reversed on 2026-08-11: a file that arrived
    with a Redmine note is linked to that note's Notepad row, so the row has to
    exist by the time step 6 runs. Attachments stay last because by then every
    possible host - project, task, note - is in GLPI.

    `redmine` is optional so existing callers and tests that never reach step 6
    keep working; without it the attachments are left untouched, since the files
    can only come from Redmine. The notes need no source client.
    """
    print()
    print(messages.APPLY_HEADER)

    # 1. Project - carries the container-15 values too, see the docstring above.
    #
    #    Guarded by the local map exactly like steps 3 and 4. The case this
    #    closes is documented in CLAUDE.md: a plugin `text` column over
    #    VARCHAR(255) makes POST /Project fail AFTER GLPI committed the project
    #    row (RDM 17444 -> project 1279), so the project exists with no
    #    container-15 row and therefore no rdmfield marker. batch/runner.py
    #    marks that item `failed`, store/batch.py lists `failed` in RETRYABLE,
    #    and --resume re-queues it. Without this guard the retry finds no marker
    #    and creates a SECOND project - an empty shell, because store.lookup DOES
    #    hit for the tasks written on the first attempt and skips them all.
    existing_project = store.lookup(plan.issue_id, "Project")
    if existing_project:
        project_id = existing_project.glpi_id
        print(
            messages.DEDUP_LOCAL_HIT.format(
                issue_id=plan.issue_id, itemtype="Project", glpi_id=project_id
            )
        )
    else:
        try:
            project_id = glpi.create_project(project_create_payload(plan))
        except ApiError:
            # 2026-11-20, RDM 2443: the POST landed - project 5630 WITH its
            # marker, since the tab container's values ride in the input - and
            # the network dropped before the answer. Every later batch then
            # saw the marker and skipped the root, leaving an empty shell.
            # Ask GLPI before giving up; a project carrying THIS root's marker
            # is ours, and step 1 simply continues with it.
            project_id = _recover_created_project(glpi, plan.issue_id)
            if project_id is None:
                raise
            print(messages.APPLY_PROJECT_RECOVERED.format(
                glpi_id=project_id, issue_id=plan.issue_id))
        store.record(plan.issue_id, project_id, "Project", status=STATUS_OK)
        print(
            messages.APPLY_PROJECT_CREATED.format(
                glpi_id=project_id, issue_id=plan.issue_id
            )
        )
    plan.glpi_project_id = project_id
    plan.glpi_ids[plan.issue_id] = project_id

    # 2. Container 15 - rdmfield is the dedup marker and must always be written.
    row_id = glpi.write_additional_fields_row(project_id, plan.container15.payload)
    print(messages.APPLY_CONTAINER15_WRITTEN.format(row_id=row_id))

    # 3. Tasks, parent before child. projects_id always points at the root
    #    project; projecttasks_id comes from the parent's entry in the map.
    for task in plan.tasks:
        existing = store.lookup(task.issue_id, "ProjectTask")
        if existing:
            plan.glpi_ids[task.issue_id] = existing.glpi_id
            print(
                messages.DEDUP_LOCAL_HIT.format(
                    issue_id=task.issue_id,
                    itemtype="ProjectTask",
                    glpi_id=existing.glpi_id,
                )
            )
            continue

        payload = dict(task.result.payload)
        payload["projects_id"] = project_id
        parent_glpi_id = plan.glpi_ids.get(task.parent_redmine_id)
        if parent_glpi_id and task.parent_redmine_id != plan.issue_id:
            payload["projecttasks_id"] = parent_glpi_id

        task_id = glpi.create_project_task(payload)
        task.glpi_id = task_id
        plan.glpi_ids[task.issue_id] = task_id
        store.record(
            task.issue_id,
            task_id,
            "ProjectTask",
            parent_redmine_id=task.parent_redmine_id,
            status=STATUS_OK,
        )
        print(messages.APPLY_TASK_CREATED.format(glpi_id=task_id, issue_id=task.issue_id))

    # 4. Faturamento: one ProjectTask of type Faturamento per tracker-15 issue,
    #    then its container-26 row. The task always hangs off the ROOT project
    #    with no projecttasks_id - a Faturamento is never nested under its
    #    Redmine parent, which is also why a skipped ancestor does not orphan it.
    #
    #    The task is the load-bearing write; the container row is not. If GLPI
    #    rejects the row, keep the task, report the values in full and carry on
    #    (spec 6.5) - aborting here would leave a project half written.
    for item in plan.faturamento:
        existing = store.lookup(item.issue_id, "ProjectTask")
        owner_root = getattr(existing, "parent_redmine_id", None)
        if existing and owner_root not in (None, plan.issue_id):
            # Shared Faturamento (2026-11-20): linked to several roots, and its
            # task already belongs to the project of the root migrated first. A
            # GLPI task has one project, so no copy is made and its container
            # row is not touched again - this root gets a pointer note instead.
            # Registered in glpi_ids so its notes and files resolve to the task
            # and dedup there, exactly as they did before this branch existed.
            item.glpi_task_id = existing.glpi_id
            plan.glpi_ids[item.issue_id] = item.glpi_task_id
            write_shared_faturamento_note(
                glpi, store, project_id, item.issue_id,
                str(item.issue.get("subject") or ""),
                existing.glpi_id, owner_root, plan.notes,
            )
            continue
        if existing:
            item.glpi_task_id = existing.glpi_id
        else:  # noqa: RET505 - the id is registered in plan.glpi_ids below
            task_payload = dict(item.core.payload)
            task_payload["projects_id"] = project_id
            item.glpi_task_id = glpi.create_project_task(task_payload)
            # The root as parent, since 2026-11-18: a Faturamento always hangs
            # off the ROOT project, and recording no parent left it invisible to
            # migration_status, which finds a tree's tasks by parent - RDM 20438
            # read 4 tasks and 10 files while GLPI held 5 and 11.
            store.record(
                item.issue_id, item.glpi_task_id, "ProjectTask",
                parent_redmine_id=plan.issue_id, status=STATUS_OK,
            )
            print(
                messages.APPLY_FATURAMENTO_TASK_CREATED.format(
                    glpi_id=item.glpi_task_id, issue_id=item.issue_id
                )
            )

        # Faturamento task ids used to live only on the item, so nothing else
        # could find them. Registering them here is what lets an attachment
        # resolve its host in step 5, and it also fills the GLPI column of the
        # tree in the report - _tree_lines reads exactly this map.
        plan.glpi_ids[item.issue_id] = item.glpi_task_id

        try:
            row = glpi.create_faturamento_row(item.glpi_task_id, item.result.payload)
        except ApiError as exc:
            item.written = False
            note = messages.APPLY_FATURAMENTO_DEGRADED.format(
                issue_id=item.issue_id,
                task_id=item.glpi_task_id,
                detail=messages.redact(exc),
            )
            print(note)
            plan.notes.append(note)
            continue
        item.glpi_id = row
        store.record(item.issue_id, row, ITEMTYPE_FATURAMENTO, status=STATUS_OK)
        print(
            messages.APPLY_FATURAMENTO_CREATED.format(
                row_id=row, task_id=item.glpi_task_id, issue_id=item.issue_id
            )
        )

    # 5. Notes -> GLPI Notepad rows. BEFORE the files, and the order is not
    # cosmetic: a file that arrived with a note is linked to that note's Notepad
    # row, so the row has to exist first. Needs no Redmine client - the journal
    # text came down with the tree during the plan phase.
    apply_notes(glpi, plan, store)

    # 6. Attachments -> GLPI Documents, last, because by now every possible host
    # exists: the project, its tasks, and the notes written a moment ago.
    if redmine is not None:
        apply_attachments(glpi, redmine, plan, store)

    print(messages.APPLY_DONE)


def write_shared_faturamento_note(
    glpi: GlpiClient,
    store: MigrationStore,
    project_id: int,
    fat_id: int,
    subject: str,
    task_id: int,
    owner_root: int,
    log: list[str] | None = None,
) -> int | None:
    """Pointer note on `project_id` for a Faturamento owned by another root.

    Dedup by the `rdmshared:<fat id>` marker on THIS project's Notes, so a
    re-run - or the backfill in link_shared_faturamentos.py, which calls this
    same function - never writes it twice. A refusal is reported and swallowed:
    the project is complete without the pointer, which is only a signpost.
    Returns the Notepad id, or None when the write failed.
    """
    owner = store.lookup(owner_root, "Project")
    owner_project = owner.glpi_id if owner else "?"
    marker = f"{SHARED_FATURAMENTO_MARKER_PREFIX}{int(fat_id)}"
    fields = dict(fat_id=fat_id, owner_project=owner_project, owner_root=owner_root)
    try:
        found = glpi.find_notepad_with_marker("Project", project_id, marker)
        if found:
            print(messages.APPLY_SHARED_FATURAMENTO_NOTE_EXISTS.format(
                note_id=found.get("id"), **fields))
            return int(found.get("id") or 0) or None
        note_id = glpi.create_notepad(
            "Project", project_id,
            messages.SHARED_FATURAMENTO_NOTE.format(
                marker=marker, subject=subject, task_id=task_id, **fields
            ),
        )
    except ApiError as exc:
        text = messages.APPLY_SHARED_FATURAMENTO_NOTE_FAILED.format(
            detail=messages.redact(exc), **fields)
        print(text)
        if log is not None:
            log.append(text)
        return None
    text = messages.APPLY_SHARED_FATURAMENTO_NOTE_WRITTEN.format(
        note_id=note_id, project_id=project_id, **fields)
    print(text)
    if log is not None:
        log.append(text)
    return note_id


def apply_attachments(
    glpi: GlpiClient,
    redmine: RedmineClient,
    plan: ProjectPlan,
    store: MigrationStore,
) -> None:
    """Upload each planned attachment and link it to its host item.

    Degrades, never aborts. By the time this runs the project, its tasks and
    its Faturamento rows are already written; raising here would leave a
    half-migrated project behind for the sake of one file. Every failure sets an
    outcome on the PlannedAttachment, adds a note to the report and moves on -
    the same rule the container-26 row follows in step 4.
    """
    pending = [
        item
        for item in plan.attachments
        if item.outcome is AttachmentOutcome.PLANNED and item.host_itemtype
    ]
    if not pending:
        return

    print()
    print(messages.APPLY_ATTACHMENTS_HEADER.format(count=len(pending)))

    for item in pending:
        host_itemtype = item.host_itemtype
        host_id = plan.glpi_ids.get(item.host_redmine_id)
        if not host_id:
            # The host was planned but never created (a task whose POST failed,
            # or a Faturamento that degraded). Not a file problem - say so.
            item.outcome = AttachmentOutcome.NO_HOST
            item.detail = messages.REPORT_ATTACHMENT_HOST_MISSING
            note = messages.APPLY_ATTACHMENT_NO_HOST.format(
                attachment_id=item.attachment_id,
                issue_id=item.issue_id,
                filename=item.filename,
            )
            print(note)
            plan.notes.append(note)
            continue

        try:
            _migrate_one_attachment(
                glpi, redmine, item, host_itemtype, host_id, store, plan
            )
        except ApiError as exc:
            # The outcome was already set by the helper where it knew which
            # step failed; this is the catch-all for anything it did not.
            if item.outcome is AttachmentOutcome.PLANNED:
                item.outcome = AttachmentOutcome.FAILED_UPLOAD
            item.detail = messages.redact(exc)
            note = messages.APPLY_ATTACHMENT_FAILED.format(
                attachment_id=item.attachment_id,
                issue_id=item.issue_id,
                filename=item.filename,
                detail=messages.redact(exc),
            )
            print(note)
            plan.notes.append(note)


def _note_host(plan: ProjectPlan, item) -> int | None:
    """The Notepad row this file should ALSO be linked to, if any.

    A file that arrived with a Redmine note is attached to that note as well -
    what GLPI's own UI does, verified 2026-08-11 on Notepad 50 / Document_Item
    119. Step 5 wrote those rows a moment ago, so the id is in
    `plan.glpi_notepad_ids`.

    This is strictly an EXTRA link. The document is always linked to the project
    or task first, so it appears on the Documentos tab where users look for it;
    a note that failed to write costs the convenience link and nothing else.
    """
    if not item.host_journal_id:
        return None
    return plan.glpi_notepad_ids.get(item.host_journal_id)


def _migrate_one_attachment(
    glpi: GlpiClient,
    redmine: RedmineClient,
    item,
    host_itemtype: str,
    host_id: int,
    store: MigrationStore,
    plan: ProjectPlan,
) -> None:
    """One attachment: dedup, download, upload, link, record.

    GLPI is asked first and the local map second - deliberately the same order
    as the project's own dedup (spec 9.1). The marker in the document's comment
    survives a lost migration.db; the SQLite row is a crash guard, not the
    authority.

    Every link goes through `_link_all_hosts`: the project or task always, and
    the file's note as well when it came with one.
    """
    existing = glpi.find_document_by_marker(item.attachment_id)
    if existing:
        document_id = int(existing[0]["id"])
        item.glpi_document_id = document_id
        item.outcome = AttachmentOutcome.DEDUP_GLPI
        _link_all_hosts(glpi, document_id, host_itemtype, host_id, plan, item)
        store.record(
            item.attachment_id,
            document_id,
            ITEMTYPE_DOCUMENT,
            parent_redmine_id=item.issue_id,
            status=STATUS_OK,
        )
        print(
            messages.APPLY_ATTACHMENT_DEDUP.format(
                attachment_id=item.attachment_id,
                issue_id=item.issue_id,
                glpi_id=document_id,
            )
        )
        return

    local = store.lookup(item.attachment_id, ITEMTYPE_DOCUMENT)
    if local:
        # The marker is gone from GLPI but the map still points at a document.
        # Trust it only if the document is really there; otherwise fall through
        # and upload again rather than silently losing the file.
        if glpi.get_item(ITEMTYPE_DOCUMENT, local.glpi_id):
            item.glpi_document_id = local.glpi_id
            item.outcome = AttachmentOutcome.DEDUP_LOCAL
            _link_all_hosts(
                glpi, local.glpi_id, host_itemtype, host_id, plan, item
            )
            return

    with tempfile.TemporaryDirectory(prefix="rdm-anexo-") as workdir:
        # Redmine filenames carry accents, spaces and slashes-in-subject; only
        # the basename is used and the directory is thrown away either way.
        local_path = Path(workdir) / (Path(item.filename).name or "anexo")
        try:
            redmine.download_attachment(item.content_url, local_path)
        except ApiError:
            item.outcome = AttachmentOutcome.FAILED_DOWNLOAD
            raise

        try:
            document_id = glpi.upload_document(
                local_path,
                name=item.filename,
                comment=_document_comment(item),
                # The document has to be born in the same entity as the item it
                # will hang off, or Document_Item is refused - see the docstring
                # on upload_document. Every host of one plan (project, tasks)
                # shares the project's entity, so one value covers them all.
                entities_id=plan.core.payload.get("entities_id"),
            )
        except ApiError:
            item.outcome = AttachmentOutcome.FAILED_UPLOAD
            raise

    item.glpi_document_id = document_id
    store.record(
        item.attachment_id,
        document_id,
        ITEMTYPE_DOCUMENT,
        parent_redmine_id=item.issue_id,
        status=STATUS_OK,
    )

    try:
        _link_all_hosts(glpi, document_id, host_itemtype, host_id, plan, item)
    except ApiError:
        # The document exists and is recorded; only the link is missing, and
        # that is a different repair than a re-upload. Say which one it is.
        item.outcome = AttachmentOutcome.FAILED_LINK
        raise

    item.outcome = AttachmentOutcome.UPLOADED
    print(
        messages.APPLY_ATTACHMENT_UPLOADED.format(
            attachment_id=item.attachment_id,
            issue_id=item.issue_id,
            glpi_id=document_id,
            # The RESOLVED host, not the planned one: those differ whenever the
            # file rides on a note, and printing "Project 52" for Notepad 52
            # would send anyone reading the log to the wrong table.
            itemtype=host_itemtype,
            items_id=host_id,
            filename=item.filename,
        )
    )


def _link_all_hosts(
    glpi: GlpiClient,
    document_id: int,
    host_itemtype: str,
    host_id: int,
    plan: ProjectPlan,
    item,
) -> None:
    """Link the document to its item, and to its note when it has one.

    The ITEM link is the one that always happens: it is what puts the file on
    the Documentos tab, which is where users go to find every file of a project
    in one place. Closed decision 2026-08-11, after a first cut that put a
    note's file only on the note - GLPI's own UI does that, but it hides the
    file from the tab people actually browse.

    The NOTE link is an addition, and its failure is not the file's failure: the
    document is already on the project by then. It is reported and skipped, not
    raised, so one broken note cannot mark a perfectly migrated file as failed.
    """
    _ensure_link(glpi, document_id, host_itemtype, host_id)

    notepad_id = _note_host(plan, item)
    if not notepad_id:
        return
    try:
        _ensure_link(glpi, document_id, ITEMTYPE_NOTEPAD, notepad_id)
    except ApiError as exc:
        note = messages.APPLY_ATTACHMENT_NOTE_LINK_FAILED.format(
            attachment_id=item.attachment_id,
            journal_id=item.host_journal_id,
            detail=messages.redact(exc),
        )
        print(note)
        plan.notes.append(note)


def _ensure_link(glpi: GlpiClient, document_id: int, itemtype: str, items_id: int) -> None:
    """Link the document to the item unless that link already exists.

    Checked rather than blindly posted: GLPI refuses a duplicate Document_Item,
    and that refusal would otherwise read as a real failure on a re-run.
    """
    for row in glpi.document_links(itemtype, items_id):
        if str(row.get("documents_id")) == str(int(document_id)):
            return
    glpi.link_document(document_id, itemtype, items_id)


def _document_comment(item) -> str:
    """Document.comment: the dedup marker first, then the Redmine provenance.

    The marker MUST stay on its own first line - find_document_by_marker
    compares whole lines so that rdmattachment:2931 cannot match
    rdmattachment:29314.
    """
    lines = [
        f"{DOCUMENT_MARKER_PREFIX}{item.attachment_id}",
        messages.DOCUMENT_ORIGIN.format(
            issue_id=item.issue_id, attachment_id=item.attachment_id
        ),
    ]
    if item.description:
        lines.append(messages.DOCUMENT_DESCRIPTION.format(text=item.description))
    if item.author or item.created_on:
        lines.append(
            messages.DOCUMENT_AUTHOR.format(
                author=item.author or "?", created_on=item.created_on or "?"
            )
        )
    return "\n".join(lines)


def apply_notes(glpi: GlpiClient, plan: ProjectPlan, store: MigrationStore) -> None:
    """Write each planned note as a Notepad row on its host item.

    Degrades, never aborts - the same rule as the attachments and the
    container-26 row. By the time this runs the project, its tasks and its
    files are already in GLPI; raising here would leave a half-migrated project
    behind for the sake of one note.
    """
    pending = [
        item
        for item in plan.notes_planned
        if item.outcome is NoteOutcome.PLANNED and item.host_itemtype
    ]
    if not pending:
        return

    print()
    print(messages.APPLY_NOTES_HEADER.format(count=len(pending)))

    for item in pending:
        host_id = plan.glpi_ids.get(item.host_redmine_id)
        if not host_id:
            # The host was planned but never created (a task whose POST failed,
            # or a Faturamento that degraded). Not a note problem - say so.
            item.outcome = NoteOutcome.NO_HOST
            item.detail = messages.REPORT_NOTE_HOST_MISSING
            note = messages.APPLY_NOTE_NO_HOST.format(
                journal_id=item.journal_id, issue_id=item.issue_id
            )
            print(note)
            plan.notes.append(note)
            continue

        try:
            _migrate_one_note(glpi, item, host_id, store)
            # Registered in ONE place, whatever branch produced the id: step 6
            # looks a file's note up here, and a note missing from this map
            # silently sends its files back to the project.
            if item.glpi_notepad_id:
                plan.glpi_notepad_ids[item.journal_id] = item.glpi_notepad_id
        except ApiError as exc:
            item.outcome = NoteOutcome.FAILED_WRITE
            item.detail = messages.redact(exc)
            note = messages.APPLY_NOTE_FAILED.format(
                journal_id=item.journal_id,
                issue_id=item.issue_id,
                detail=messages.redact(exc),
            )
            print(note)
            plan.notes.append(note)


def _migrate_one_note(
    glpi: GlpiClient, item, host_id: int, store: MigrationStore
) -> None:
    """One note: dedup, write, record.

    GLPI is asked first and the local map second - deliberately the same order
    as the project's own dedup (spec 9.1) and the attachments'. The marker in
    the note's own content survives a lost migration.db.

    Simpler than its attachment twin in one way and stricter in another: there
    is nothing to download, but the GLPI lookup is scoped to this host item,
    because a Notepad row cannot outlive the item it hangs off.
    """
    existing = glpi.find_notepad_by_marker(
        item.host_itemtype, host_id, item.journal_id
    )
    if existing:
        notepad_id = int(existing["id"])
        item.glpi_notepad_id = notepad_id
        item.outcome = NoteOutcome.DEDUP_GLPI
        store.record(
            item.journal_id,
            notepad_id,
            ITEMTYPE_NOTEPAD,
            parent_redmine_id=item.issue_id,
            status=STATUS_OK,
        )
        print(
            messages.APPLY_NOTE_DEDUP.format(
                journal_id=item.journal_id,
                issue_id=item.issue_id,
                glpi_id=notepad_id,
            )
        )
        return

    local = store.lookup(item.journal_id, ITEMTYPE_NOTEPAD)
    if local:
        # The marker is gone from GLPI but the map still points at a row. Trust
        # it only if the row is really there; otherwise fall through and write
        # again rather than silently losing the text.
        if glpi.get_item(ITEMTYPE_NOTEPAD, local.glpi_id):
            item.glpi_notepad_id = local.glpi_id
            item.outcome = NoteOutcome.DEDUP_LOCAL
            return

    notepad_id = glpi.create_notepad(
        item.host_itemtype, host_id, _notepad_content(item)
    )
    item.glpi_notepad_id = notepad_id
    item.outcome = NoteOutcome.WRITTEN
    store.record(
        item.journal_id,
        notepad_id,
        ITEMTYPE_NOTEPAD,
        parent_redmine_id=item.issue_id,
        status=STATUS_OK,
    )
    print(
        messages.APPLY_NOTE_WRITTEN.format(
            journal_id=item.journal_id,
            issue_id=item.issue_id,
            glpi_id=notepad_id,
            itemtype=item.host_itemtype,
            items_id=host_id,
        )
    )


def _notepad_content(item) -> str:
    """Notepad.content: the dedup marker first, then provenance, then the text.

    The marker MUST stay on its own first line - find_notepad_by_marker compares
    whole lines so that rdmnote:1559 cannot match rdmnote:155016. It is
    deliberately NOT folded into the author line, readable as that would be: the
    author name is re-read from Redmine on every run and a marker that moved
    with it would stop matching, turning dedup into duplication.

    The original text is copied verbatim - it is migrated data, never rewritten
    or translated.
    """
    header = [
        f"{NOTE_MARKER_PREFIX}{item.journal_id}",
        messages.NOTE_ORIGIN.format(
            issue_id=item.issue_id, journal_id=item.journal_id
        ),
    ]
    if item.author or item.created_on:
        header.append(
            messages.NOTE_AUTHOR.format(
                author=item.author or "?", created_on=item.created_on or "?"
            )
        )
    if item.private:
        # GLPI's Notepad has no privacy flag, so the fact is carried as text.
        # A private Redmine note becomes visible to everyone who can see the
        # project; saying so is the least the migration can do.
        header.append(messages.NOTE_PRIVATE)
    if item.attachment_names:
        # The files themselves are migrated by step 5 as Documents; this only
        # names them, so the note still reads as it did in Redmine.
        header.append(messages.NOTE_FILES.format(names=", ".join(item.attachment_names)))
    return "\n".join([*header, "", item.text])


def confirm_apply() -> bool:
    """Explicit confirmation, required after the plan report (spec 9.2)."""
    try:
        answer = input(messages.APPLY_CONFIRM_PROMPT)
    except EOFError:
        return False
    return answer.strip().casefold() in messages.APPLY_CONFIRM_ACCEPT


def main(argv: list[str] | None = None) -> int:
    # PT-BR text is accented; force UTF-8 so Windows consoles and redirected
    # output render it correctly.
    # line_buffering keeps stdout and stderr interleaved in the order they were
    # written; without it a buffered stdout can surface after an unbuffered
    # stderr message and make the output read out of sequence.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        except (AttributeError, ValueError):  # pragma: no cover
            pass

    args = build_parser().parse_args(argv)

    try:
        settings = load_settings()
    except ConfigError as exc:
        detail = str(exc)
        if detail == "REDMINE_URL":
            print(messages.CONFIG_REDMINE_URL_INVALID, file=sys.stderr)
        else:
            print(messages.CONFIG_MISSING_VARS.format(names=detail), file=sys.stderr)
        return EXIT_CONFIG

    # Register every token so redact() can scrub it from any output.
    messages.register_secrets(settings.secret_values())

    try:
        mapping = load_yaml("mapping.yml")
    except ConfigError as exc:
        print(messages.CONFIG_FILE_UNREADABLE.format(path=exc), file=sys.stderr)
        return EXIT_CONFIG

    print(messages.CLI_MODE_APPLY if args.apply else messages.CLI_MODE_DRY_RUN)
    print()

    # False until initSession has actually answered. The ApiError handler at
    # the bottom reads it to choose between "your tokens are wrong" and "GLPI
    # refused something mid-run"; those are different repairs.
    session_open = False
    try:
        with GlpiClient(
            settings.glpi_url, settings.glpi_user_token, settings.glpi_app_token
        ) as glpi, RedmineClient(settings.redmine_url, settings.redmine_api_key) as redmine:
            session_open = True
            if not run_preflight(glpi, redmine, mapping, args.issue):
                print(messages.PREFLIGHT_ABORTED, file=sys.stderr)
                return EXIT_FAILED

            # Deduplication before anything else (spec 9.1). v1 does not
            # update projects that already exist.
            existing_project = check_already_migrated(glpi, args.issue)
            if existing_project:
                print(
                    messages.DEDUP_ALREADY_MIGRATED.format(
                        issue_id=args.issue, glpi_id=existing_project
                    ),
                    file=sys.stderr,
                )
                return EXIT_FAILED

            plan = build_project_plan(
                glpi,
                redmine,
                mapping,
                args.issue,
                skip_attachments=args.skip_attachments,
                skip_notes=args.skip_notes,
            )

            print()
            print(Reporter(plan, apply_mode=args.apply).render())

            if args.apply:
                if not (args.yes or confirm_apply()):
                    print(messages.APPLY_CANCELLED)
                    return EXIT_OK
                with MigrationStore(args.db) as store:
                    apply_plan(glpi, plan, store, redmine=redmine)
                # Re-render so the report shows the Redmine -> GLPI ids.
                print()
                print(Reporter(plan, apply_mode=True).render())

            if args.report:
                saved = Reporter(plan, apply_mode=args.apply).save(args.report)
                print()
                print(messages.REPORT_SAVED.format(path=saved))

            return EXIT_OK
    except ApiError as exc:
        # WHICH message depends on whether the session ever opened, and the
        # difference is not cosmetic. One except covered both until 2026-09-10,
        # so a refused POST /Project - the VARCHAR(255) case that leaves an
        # orphan project - told the operator to check tokens that had just
        # carried a full preflight. See tests/test_cli_error_routing.py.
        template = (
            messages.CLI_RUN_FAILED if session_open
            else messages.PREFLIGHT_SESSION_FAILED
        )
        print(template.format(detail=messages.redact(exc)), file=sys.stderr)
        return EXIT_FAILED
    except KeyboardInterrupt:
        print(messages.CLI_INTERRUPTED, file=sys.stderr)
        return EXIT_FAILED


if __name__ == "__main__":
    raise SystemExit(main())
