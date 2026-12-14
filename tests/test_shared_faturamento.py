"""A Faturamento linked to several roots: one task, a pointer note elsewhere.

Decision of 2026-11-20 (option 2). Faturamentos RDM 15416-15419 are linked by
relation to twelve Telecom roots; a GLPI ProjectTask has one project, so the
first root migrated owns the task and every other root gets a Note that says
where it is - written once, whatever the number of re-runs.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from clients.errors import ApiError  # noqa: E402
from main import write_shared_faturamento_note  # noqa: E402
from store.db import MigrationStore  # noqa: E402


class FakeGlpi:
    def __init__(self, refuse=False):
        self.notes: dict[int, list[dict]] = {}
        self.refuse = refuse

    def find_notepad_with_marker(self, itemtype, items_id, marker):
        for row in self.notes.get(items_id, []):
            if marker in row["content"].splitlines():
                return row
        return None

    def create_notepad(self, itemtype, items_id, content):
        if self.refuse:
            raise ApiError("Você não tem permissão para executar essa ação.")
        rows = self.notes.setdefault(items_id, [])
        rows.append({"id": 100 + len(rows), "content": content})
        return rows[-1]["id"]


def _store(tmp_path):
    store = MigrationStore(tmp_path / "m.db")
    store.record(15415, 3272, "Project")
    store.record(15302, 3273, "Project")
    store.record(15416, 16508, "ProjectTask", parent_redmine_id=15415)
    return store


def test_the_note_points_at_the_owner_project_and_task(tmp_path):
    glpi = FakeGlpi()
    note = write_shared_faturamento_note(
        glpi, _store(tmp_path), 3273, 15416, "Baterias", 16508, 15415
    )
    content = glpi.notes[3273][0]["content"]
    assert note == 100
    assert content.splitlines()[0] == "rdmshared:15416", "marker on its own first line"
    assert "GLPI 3272" in content and "RDM 15415" in content and "16508" in content


def test_a_rerun_does_not_write_it_twice(tmp_path):
    glpi, store = FakeGlpi(), _store(tmp_path)
    for _ in range(3):
        write_shared_faturamento_note(glpi, store, 3273, 15416, "B", 16508, 15415)
    assert len(glpi.notes[3273]) == 1


def test_a_refusal_is_reported_not_raised(tmp_path):
    log: list[str] = []
    note = write_shared_faturamento_note(
        FakeGlpi(refuse=True), _store(tmp_path), 3273, 15416, "B", 16508, 15415, log
    )
    assert note is None
    assert log and log[0].startswith("[AVISO]")


# -- the apply_plan branch ---------------------------------------------------


def test_apply_reuses_the_task_writes_the_pointer_and_leaves_the_row_alone(tmp_path):
    import main
    from report.reporter import PlannedFaturamento
    from tests.test_apply_project_dedup import minimal_plan
    from transform.mapper import MappingResult

    store = _store(tmp_path)

    class Glpi(FakeGlpi):
        rows_written = 0
        tasks_created = 0

        def create_project(self, _payload):
            return 3273

        def write_additional_fields_row(self, _project_id, _values):
            return 1

        def create_project_task(self, _payload):
            self.tasks_created += 1
            return 99999

        def create_faturamento_row(self, _task_id, _values):
            self.rows_written += 1
            return 1

        def notepad_rows(self, *_args):
            return []

    glpi = Glpi()
    plan = minimal_plan(15302)
    plan.faturamento.append(
        PlannedFaturamento(
            issue={"id": 15416, "subject": "Baterias"},
            result=MappingResult(payload={}, records=[]),
            core=MappingResult(payload={"name": "Baterias"}, records=[]),
        )
    )

    main.apply_plan(glpi, plan, store, redmine=None)

    assert glpi.tasks_created == 0, "no copy of a task another project owns"
    assert glpi.rows_written == 0, "the owner's container row is not touched"
    assert plan.glpi_ids[15416] == 16508
    assert glpi.notes[3273][0]["content"].startswith("rdmshared:15416")
