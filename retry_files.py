"""Re-send the files of an ALREADY migrated project that did not make it.

Opened 2026-11-20. A file can fail while its project succeeds: GLPI dropped
the connection mid-upload (RDM 15459), the network went away (RDM 4705, six
files, batch 7) or Redmine did (RDM 17536). `main.py` refuses an already
migrated root, so until now those files had only the manual-upload list.

What it does, for each `--issue`:
  1. checks GLPI's own marker - the project must exist (spec 9.1);
  2. rebuilds the plan from Redmine and fills every GLPI id from the local map
     (project, tasks, Faturamentos) - nothing is created, no task, no row;
  3. runs ONLY the notes and files phases. Both deduplicate against GLPI by
     marker (`rdmnote:`, `rdmattachment:`), so whatever is already there comes
     back DEDUP_GLPI and only the missing files are uploaded;
  4. replaces the root's latest apply report with the new one, so the
     dashboard stops listing files that are now in GLPI. The old report is
     kept beside it as `RDM<n>.txt.<timestamp>.orig`.

`--complete` (2026-11-20) is for a root whose POST /Project landed while the
answer did not: RDM 2443 -> project 5630, created WITH its marker (the tab
container's values ride in the POST input) right before a network drop. The
marker makes every batch skip it, so it would stay an empty shell. This mode
records that project in the local map and runs the whole `apply_plan`, whose
step 1 then reuses it - no second project - and writes the tasks,
Faturamentos, notes and files. Only for roots whose map has NO tasks yet:
tasks carry no GLPI marker, so the map is their only guard.

Dry-run by default. The Redmine API is only read.

    python retry_files.py --issue 4705
    python retry_files.py --issue 4705,15459,17536 --apply --yes
    python retry_files.py --issue 2443 --complete --apply --yes
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from clients.errors import ApiError
from clients.glpi import GlpiClient
from clients.redmine import RedmineClient
from config.settings import DEFAULT_DB_PATH, ConfigError, load_settings, load_yaml
from main import (
    apply_attachments,
    apply_notes,
    apply_plan,
    build_project_plan,
    check_already_migrated,
    run_preflight,
)
from migration_status import _latest_apply_reports, ledger_runs
from report import messages
from report.reporter import Reporter
from store.db import MigrationStore
from transform.attachments import AttachmentOutcome


def fill_ids(plan, project_id: int, store: MigrationStore) -> list[int]:
    """Every GLPI id the notes and files phases need, from the local map.

    Returns the issue ids that have NO task in the map - their files cannot
    find a host, and the caller says so rather than inventing one.
    """
    plan.glpi_project_id = project_id
    plan.glpi_ids[plan.issue_id] = project_id
    missing = []
    for item in list(plan.tasks) + list(plan.faturamento):
        entry = store.lookup(item.issue_id, "ProjectTask")
        if entry is None:
            missing.append(item.issue_id)
            continue
        plan.glpi_ids[item.issue_id] = entry.glpi_id
        if hasattr(item, "glpi_task_id"):
            item.glpi_task_id = entry.glpi_id
        else:
            item.glpi_id = entry.glpi_id
    return missing


def _last_run_of(db: str, issue_id: int) -> str | None:
    import sqlite3

    conn = sqlite3.connect(db)
    try:
        row = conn.execute(
            "SELECT run_id FROM batch_item WHERE issue_id = ? ORDER BY run_id DESC LIMIT 1",
            (int(issue_id),),
        ).fetchone()
    except sqlite3.Error:
        row = None
    conn.close()
    return row[0] if row else None


def replace_report(reports_dir: Path, db: str, issue_id: int, text: str) -> Path | None:
    runs = ledger_runs(db) or set()
    name = f"RDM{issue_id}.txt"
    hits = [p for p in _latest_apply_reports(reports_dir, runs) if p.name == name]
    if not hits:
        # A root that failed before its report existed (the --complete case):
        # file the report where its batch would have.
        run = _last_run_of(db, issue_id)
        if run is None:
            return None
        target = reports_dir / run / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target
    target = hits[0]
    target.rename(target.with_name(f"{name}.{datetime.now():%Y%m%d-%H%M%S}.orig"))
    target.write_text(text, encoding="utf-8")
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--issue", required=True, help="um ou mais ids, separados por vírgula")
    parser.add_argument("--complete", action="store_true",
                        help="raiz com projeto criado e nada mais: grava tudo o que falta")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH))
    parser.add_argument("--reports", default="reports")
    args = parser.parse_args()
    issues = [int(x) for x in args.issue.split(",") if x.strip()]

    try:
        settings = load_settings()
        mapping = load_yaml("mapping.yml")
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    messages.register_secrets(settings.secret_values())
    print(messages.CLI_MODE_APPLY if args.apply else messages.CLI_MODE_DRY_RUN)

    failed = 0
    with GlpiClient(
        settings.glpi_url, settings.glpi_user_token, settings.glpi_app_token
    ) as glpi, RedmineClient(settings.redmine_url, settings.redmine_api_key) as redmine, \
            MigrationStore(args.db) as store:
        if not run_preflight(glpi, redmine, mapping, issues[0]):
            print(messages.PREFLIGHT_ABORTED, file=sys.stderr)
            return 1
        for issue_id in issues:
            print(f"\n== RDM {issue_id} ==")
            try:
                project_id = check_already_migrated(glpi, issue_id)
                if not project_id:
                    print(f"  RDM {issue_id} não foi migrada - use main.py ou o lote.")
                    failed += 1
                    continue
                plan = build_project_plan(glpi, redmine, mapping, issue_id)
                if args.complete:
                    known = store._conn.execute(
                        "SELECT COUNT(*) FROM migration_map WHERE parent_redmine_id = ? "
                        "AND glpi_itemtype = 'ProjectTask'", (issue_id,),
                    ).fetchone()[0]
                    if known:
                        print(f"  RDM {issue_id} já tem {known} tarefa(s) no mapa - "
                              "--complete é só para projeto sem nada; use sem a opção.")
                        failed += 1
                        continue
                    print(f"  Projeto GLPI {project_id} existe com marcador; serão gravadas "
                          f"{len(plan.tasks)} tarefa(s), {len(plan.faturamento)} "
                          f"Faturamento(s), notas e arquivos.")
                    if not args.apply:
                        continue
                    if not store.lookup(issue_id, "Project"):
                        store.record(issue_id, project_id, "Project")
                    apply_plan(glpi, plan, store, redmine=redmine)
                    missing = []
                else:
                    missing = fill_ids(plan, project_id, store)
                for task_issue in missing:
                    print(f"  [AVISO] RDM {task_issue} não tem tarefa no mapa local; "
                          "os arquivos dela ficam sem destino.")
                if not args.complete:
                    files = [a for a in plan.attachments
                             if a.outcome is AttachmentOutcome.PLANNED and a.host_itemtype]
                    print(f"  Projeto GLPI {project_id}: {len(files)} arquivo(s) a conferir "
                          "(os que já estão no GLPI são reconhecidos e não são reenviados).")
                    if not args.apply:
                        continue
                    apply_notes(glpi, plan, store)
                    apply_attachments(glpi, redmine, plan, store)
            except ApiError as exc:
                print(f"  FALHA em RDM {issue_id}: {messages.redact(exc)}")
                failed += 1
                continue

            counts: dict[str, int] = {}
            for item in plan.attachments:
                counts[item.outcome.name] = counts.get(item.outcome.name, 0) + 1
            print(f"  Resultado dos arquivos: {counts}")
            path = replace_report(
                Path(args.reports), args.db, issue_id,
                Reporter(plan, apply_mode=True).render(),
            )
            print(f"  Relatório atualizado: {path}" if path
                  else "  (nenhum relatório de gravação anterior para substituir)")

    if not args.apply:
        print("\nSimulação: nada foi gravado. Use --apply para reenviar.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
