"""retry_files.py fills every GLPI id from the map and creates nothing.

Opened 2026-11-20 for files that failed while their project succeeded
(RDM 4705: six files lost to a network drop in batch 7).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from report.reporter import PlannedFaturamento, PlannedTask  # noqa: E402
from retry_files import fill_ids  # noqa: E402
from store.db import MigrationStore  # noqa: E402
from tests.test_apply_project_dedup import minimal_plan  # noqa: E402
from transform.mapper import MappingResult  # noqa: E402


def test_ids_come_from_the_map_and_a_missing_task_is_named(tmp_path):
    store = MigrationStore(tmp_path / "m.db")
    store.record(4706, 9001, "ProjectTask", parent_redmine_id=4705)
    store.record(4707, 9002, "ProjectTask", parent_redmine_id=4705)
    empty = MappingResult(payload={}, records=[])
    plan = minimal_plan(4705)
    plan.tasks += [
        PlannedTask(issue={"id": 4706}, result=empty, depth=1, parent_redmine_id=4705),
        PlannedTask(issue={"id": 4708}, result=empty, depth=1, parent_redmine_id=4705),
    ]
    plan.faturamento.append(PlannedFaturamento(issue={"id": 4707}, result=empty, core=empty))

    missing = fill_ids(plan, 4184, store)

    assert plan.glpi_ids == {4705: 4184, 4706: 9001, 4707: 9002}
    assert plan.faturamento[0].glpi_task_id == 9002
    assert missing == [4708], "a task the map does not know is reported, never guessed"
