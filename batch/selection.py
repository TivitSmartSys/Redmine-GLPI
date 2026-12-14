"""Which roots still need migrating.

Measured 2026-08-27: Redmine has exactly four projects, and every in-scope root
is parentless. Three projects hold roots; "Configuração REDE CORP VOIP" holds no
issues at all, of any tracker, so it has no entry here.
"""

from __future__ import annotations

from config.settings import MARKER_SOURCES

# Redmine project identifier -> the root tracker whose issues live in it.
# Each project holds exactly one root tracker; the asymmetry is measured, not
# assumed (tracker 39 is a root tracker only, tracker 40 a task tracker only).
REDMINE_PROJECTS = {
    "projetos-telecom": 14,   # Área de Telecom  - 5451 roots
    "hydro": 42,              # HYDRO            -  170 roots
    "operacao-cemig": 39,     # Operação CEMIG   -    6 roots
}


def migrated_markers(glpi) -> set[int]:
    """Every Redmine id GLPI already claims, from ONE bulk read.

    One read, not one search per root: at 5627 roots the per-issue path is the
    difference between a minute and an hour before any work starts. Non-numeric
    markers are ignored - the poisoned import left values like 'RDM123' and an
    ISO timestamp behind.

    One read per container in MARKER_SOURCES: the inactive container 17 still
    holds the markers of every project migrated before 2026-11-12.
    """
    found: set[int] = set()
    for itemtype, column in MARKER_SOURCES:
        for row in glpi.iter_all_rows(itemtype):
            value = str(row.get(column) or "").strip()
            if value.isdigit():
                found.add(int(value))
    return found


def candidate_roots(
    redmine, tracker_id: int, project_id: str | int | None = None
) -> list[int]:
    """Parentless issues of one tracker, in Redmine's own order.

    `project_id` is the Redmine project identifier (the key of REDMINE_PROJECTS)
    and is passed straight to the query. It used to be omitted, which was
    correct only by accident: each root tracker was measured to live in exactly
    one project, so the tracker filter alone happened to give the same answer.
    The --project flag promises project scoping, so it now does it - the
    accident is not something a 5627-item run should lean on.
    """
    return [
        int(issue["id"])
        for issue in redmine.iter_issues(tracker_id, project_id=project_id)
        if not issue.get("parent")
    ]


def pending_roots(
    glpi,
    redmine,
    tracker_id: int,
    limit: int | None = None,
    project_id: str | int | None = None,
) -> list[int]:
    already = migrated_markers(glpi)
    pending = [
        rid
        for rid in candidate_roots(redmine, tracker_id, project_id=project_id)
        if rid not in already
    ]
    return pending if limit is None else pending[:limit]  # Test None explicitly; limit=0 must mean none, not all.


def select_issues(
    pending: list[int], wanted: list[int], migrated: set[int]
) -> tuple[list[int], list[int], list[int]]:
    """Restrict a pending queue to the RDM ids the operator named (--issues).

    Returns (queue, already_migrated, not_roots). The queue keeps Redmine's
    order. An id that is neither pending nor migrated is not a root of this
    project at all - a child, another tracker, another project - and is
    refused rather than migrated as a project: the batch never builds a plan
    for an issue its own root selection did not produce.
    """
    wanted_set = set(wanted)
    queue = [rid for rid in pending if rid in wanted_set]
    already = sorted(wanted_set & migrated)
    not_roots = sorted(wanted_set - set(queue) - migrated)
    return queue, already, not_roots
