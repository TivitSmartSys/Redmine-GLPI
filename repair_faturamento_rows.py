"""Fill the Faturamento tab of tasks whose container-18 row was refused.

Opened 2026-11-20. Overnight the Fields plugin stopped pre-creating the empty
"tab" row for new ProjectTasks, so the resumed Telecom batch 7 fell through to
the direct POST, which production refuses: 61 Faturamento tasks were created
with an empty Faturamento tab. `create_faturamento_row` now fills (and so
creates) the row through the task; this script applies that to the tasks that
already exist.

For each root it rebuilds the plan (values come from Redmine, mapped exactly
as the migration maps them) and, for every Faturamento OWNED by that root whose
container row is missing from `migration_map`, calls `create_faturamento_row`
and records the row. The write reads itself back, so a row that did not land
is reported, never assumed. Dry-run by default.

    python repair_faturamento_rows.py --from-log reports/logs/batch07-resume.log
    python repair_faturamento_rows.py --roots 4677,4705 --apply --yes
"""

from __future__ import annotations

import argparse
import contextlib
import io
import re
import sys
from pathlib import Path

from clients.errors import ApiError
from clients.glpi import GlpiClient
from clients.redmine import RedmineClient
from config.settings import (
    DEFAULT_DB_PATH,
    ITEMTYPE_FATURAMENTO,
    ConfigError,
    load_settings,
    load_yaml,
)
from main import build_project_plan, run_preflight
from report import messages
from store.db import STATUS_OK, MigrationStore

_REFUSED = re.compile(r"Faturamento RDM (\d+) foi criada \(GLPI (\d+)\), mas o GLPI recusou")


def roots_from_log(path: Path, store: MigrationStore) -> list[int]:
    roots = set()
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = _REFUSED.search(line)
        if match:
            task = store.lookup(int(match.group(1)), "ProjectTask")
            if task and task.parent_redmine_id:
                roots.add(int(task.parent_redmine_id))
    return sorted(roots, reverse=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--roots", help="ids das raízes, separados por vírgula")
    source.add_argument("--from-log", type=Path, help="log de lote com as recusas")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH))
    args = parser.parse_args()

    try:
        settings = load_settings()
        mapping = load_yaml("mapping.yml")
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    messages.register_secrets(settings.secret_values())

    with MigrationStore(args.db) as store:
        roots = (
            [int(x) for x in args.roots.split(",") if x.strip()]
            if args.roots else roots_from_log(args.from_log, store)
        )
        print(f"{len(roots)} raiz(es) a conferir.")
        if args.apply and not args.yes and \
                input('Digite "sim" para gravar: ').strip().lower() != "sim":
            print("Cancelado.")
            return 1

        done = failed = 0
        with GlpiClient(
            settings.glpi_url, settings.glpi_user_token, settings.glpi_app_token
        ) as glpi, RedmineClient(settings.redmine_url, settings.redmine_api_key) as redmine:
            with contextlib.redirect_stdout(io.StringIO()):
                ok = run_preflight(glpi, redmine, mapping, roots[0]) if roots else True
            if not ok:
                print(messages.PREFLIGHT_ABORTED, file=sys.stderr)
                return 1
            for root in roots:
                try:
                    plan = build_project_plan(glpi, redmine, mapping, root)
                except ApiError as exc:
                    print(f"  FALHA ao ler RDM {root}: {messages.redact(exc)}")
                    failed += 1
                    continue
                for item in plan.faturamento:
                    task = store.lookup(item.issue_id, "ProjectTask")
                    if task is None or task.parent_redmine_id not in (None, root):
                        continue  # not created, or owned by another root
                    if store.lookup(item.issue_id, ITEMTYPE_FATURAMENTO):
                        continue  # row already recorded
                    label = f"RDM {root} → Faturamento RDM {item.issue_id} (tarefa {task.glpi_id})"
                    if not args.apply:
                        print(f"  a preencher: {label}")
                        done += 1
                        continue
                    try:
                        row = glpi.create_faturamento_row(task.glpi_id, item.result.payload)
                    except ApiError as exc:
                        print(f"  [AVISO] {label}: {messages.redact(exc)}")
                        failed += 1
                        continue
                    store.record(item.issue_id, row, ITEMTYPE_FATURAMENTO, status=STATUS_OK)
                    print(f"  [OK] {label}: linha {row}")
                    done += 1

    verb = "preenchida(s)" if args.apply else "a preencher (simulação)"
    print(f"\n{done} linha(s) {verb}, {failed} falha(s).")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
