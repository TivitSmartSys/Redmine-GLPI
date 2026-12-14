"""The dedup marker is WRITTEN through mapping.yml and READ through
MARKER_COLUMN. If the two names drift apart - as they would have on
2026-11-12, when production renamed `rdmfield` to `rdmfieldtwo` - every
project is written with a marker nobody looks for, dedup answers "not
migrated" for all of them, and a re-run duplicates the lot.
"""

from pathlib import Path

import yaml

from config.settings import MANDATORY_CONTAINER15_COLUMNS, MARKER_COLUMN

MAPPING = Path(__file__).resolve().parent.parent / "config" / "mapping.yml"


def _container15():
    return yaml.safe_load(MAPPING.read_text(encoding="utf-8"))["container15"]


def test_marker_column_is_the_one_mapping_writes_from_the_issue_id():
    issue_id_columns = [
        e["column"] for e in _container15()
        if any(s.get("from") == "issue_id" for s in e["sources"])
    ]
    assert issue_id_columns == [MARKER_COLUMN]


def test_mandatory_columns_are_all_mapped():
    mapped = {e["column"] for e in _container15()}
    assert set(MANDATORY_CONTAINER15_COLUMNS) <= mapped


# --- the inactive container 17 still holds pre-2026-11-12 markers -----------

from batch.selection import migrated_markers  # noqa: E402
from clients.glpi import GlpiClient  # noqa: E402
from config.settings import (  # noqa: E402
    ITEMTYPE_ADDITIONAL_FIELDS,
    LEGACY_ITEMTYPE_ADDITIONAL_FIELDS,
    LEGACY_MARKER_COLUMN,
)
from reset_migration import classify_marker  # noqa: E402


class _TwoContainers(GlpiClient):
    """Answers each container's search with that container's own rows."""

    def __init__(self, rows_by_itemtype):
        self._rows = rows_by_itemtype

    def _request(self, _method, path, params=None, **_kwargs):
        return list(self._rows.get(path.strip("/"), []))

    def iter_all_rows(self, itemtype, page_size=200):
        return list(self._rows.get(itemtype, []))

    def get_item(self, _itemtype, _item_id):
        return None  # host project gone -> orphan


_ROWS = {
    ITEMTYPE_ADDITIONAL_FIELDS: [{"id": 1, "items_id": 2000, MARKER_COLUMN: "20438"}],
    LEGACY_ITEMTYPE_ADDITIONAL_FIELDS: [
        {"id": 7, "items_id": 1032, LEGACY_MARKER_COLUMN: "20589"},
        # the legacy column name must not be read from the new container's
        # spelling, nor vice versa
        {"id": 8, "items_id": 1033, MARKER_COLUMN: "11111"},
    ],
}


def test_dedup_still_sees_a_project_migrated_into_container_17():
    rows = _TwoContainers(_ROWS).find_by_rdmfield(20589)
    assert [(r["items_id"], r["_marker_itemtype"]) for r in rows] == [
        (1032, LEGACY_ITEMTYPE_ADDITIONAL_FIELDS)
    ]


def test_dedup_finds_a_marker_in_the_current_container():
    rows = _TwoContainers(_ROWS).find_by_rdmfield(20438)
    assert [(r["items_id"], r["_marker_itemtype"]) for r in rows] == [
        (2000, ITEMTYPE_ADDITIONAL_FIELDS)
    ]


def test_batch_pending_list_excludes_markers_from_both_containers():
    assert migrated_markers(_TwoContainers(_ROWS)) == {20438, 20589}


def test_reset_deletes_a_legacy_marker_from_container_17():
    glpi = _TwoContainers(_ROWS)
    marker = classify_marker(glpi, glpi.find_by_rdmfield(20589)[0])
    assert marker.itemtype == LEGACY_ITEMTYPE_ADDITIONAL_FIELDS


# --- "tab" containers on production (measured 2026-11-18) -------------------
# The plugin creates the row itself when the host item is added. A second
# POST and a direct PUT on the row are both refused; the row is filled by
# updating the HOST item with `c_id`, and then read back.

class _RowWriter(GlpiClient):
    """Fake GLPI: `row` is what the plugin created; a host PUT with c_id fills
    it (like the real plugin hook) unless `plugin_ignores` is set."""

    def __init__(self, row, plugin_ignores=False):
        self.row = dict(row) if row else None
        self.plugin_ignores = plugin_ignores
        self.host_puts = []
        self.row_puts = []
        self.posts = []

    def get_container_rows(self, itemtype, items_id):
        return [dict(self.row)] if self.row else []

    def _request(self, method, path, params=None, json_body=None, **_kwargs):
        assert method == "PUT" and path.split("/")[1] in ("Project", "ProjectTask"), path
        body = dict(json_body["input"])
        self.host_puts.append((path, body))
        if not self.plugin_ignores:
            if self.row is None:  # the hook CREATES a missing row (2026-11-20)
                self.row = {"id": 3069, "items_id": body["id"]}
            self.row.update({k: v for k, v in body.items() if k not in ("id", "c_id")})
        return [{str(body["id"]): True, "message": ""}]

    def update_container_row(self, itemtype, row_id, payload):
        self.row_puts.append(payload)  # refused on production - must never be used

    def create_container_row(self, itemtype, payload):
        self.posts.append(payload)
        return 99


# The real row 1 of 2026-11-18 (RDM 20928 -> project 1058), trimmed.
_PLUGIN_ROW = {
    "id": 1, "items_id": 1058, "rdmfieldtwo": "20928",
    "valordoprojetofieldtwo": "0", "backlogfieldtwo": 0,
    "plugin_fields_tipodoprojetofielddropdowns_id": 6,
    "datadeaprovaodapropostafieldtwo": None,
}
_PLAN = {
    "rdmfieldtwo": "20928", "valordoprojetofieldtwo": "0", "backlogfieldtwo": 0,
    "plugin_fields_tipodoprojetofielddropdowns_id": 6,
}


def test_row_already_complete_is_not_rewritten():
    glpi = _RowWriter(_PLUGIN_ROW)
    assert glpi.write_additional_fields_row(1058, _PLAN) == 1
    assert glpi.host_puts == [] and glpi.row_puts == [] and glpi.posts == []


def test_row_missing_a_value_is_filled_through_the_project():
    glpi = _RowWriter({**_PLUGIN_ROW, "rdmfieldtwo": None})
    assert glpi.write_additional_fields_row(1058, _PLAN) == 1
    path, body = glpi.host_puts[0]
    assert path == "/Project/1058" and body["c_id"] == 23 and body["rdmfieldtwo"] == "20928"
    assert glpi.row_puts == []


def test_no_row_is_created():
    glpi = _RowWriter(None)
    assert glpi.write_additional_fields_row(1058, _PLAN) == 99


# The real row 78 of 2026-11-18 (RDM 20467 -> task 14094), before the fix.
_EMPTY_FATURAMENTO = {"id": 78, "items_id": 14094, "nnffield": None, "conformidadefield": 0}


def test_faturamento_fills_the_row_through_the_task():
    glpi = _RowWriter(_EMPTY_FATURAMENTO)
    assert glpi.create_faturamento_row(14094, {"nnffield": "121", "conformidadefield": 1}) == 78
    path, body = glpi.host_puts[0]
    assert path == "/ProjectTask/14094" and body["c_id"] == 18
    assert glpi.posts == [] and glpi.row_puts == []


def test_faturamento_creates_the_missing_row_through_the_task():
    """2026-11-20: the plugin stopped pre-creating rows; the POST is refused on
    production, the host PUT with c_id creates the row (task 17147 -> 3069)."""
    glpi = _RowWriter(None)
    assert glpi.create_faturamento_row(17147, {"nnffield": "121"}) == 3069
    assert len(glpi.host_puts) == 1
    assert glpi.posts == [], "the direct POST is refused on production"


def test_faturamento_falls_back_to_post_when_the_host_put_creates_nothing():
    glpi = _RowWriter(None, plugin_ignores=True)
    assert glpi.create_faturamento_row(14094, {"nnffield": "121"}) == 99
    assert len(glpi.posts) == 1


def test_an_accepted_put_that_wrote_nothing_is_a_failure():
    """GLPI answers {"id": true} whatever the plugin did - the read-back is the proof."""
    import pytest
    from clients.errors import GlpiError

    glpi = _RowWriter(_EMPTY_FATURAMENTO, plugin_ignores=True)
    with pytest.raises(GlpiError, match="nnffield"):
        glpi.create_faturamento_row(14094, {"nnffield": "121"})


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _no_readback_pause(monkeypatch):
    """The re-read pause is real time on production and none in tests."""
    monkeypatch.setattr("clients.glpi.FILL_READBACK_PAUSE_SECONDS", 0)
