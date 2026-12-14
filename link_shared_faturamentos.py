"""Backfill the pointer note for Faturamentos shared by several roots.

Decision of 2026-11-20 (option 2): a Faturamento linked by relation to several
roots lives in the project of the root migrated first - a GLPI ProjectTask has
one project - and every other root gets a Note saying where it is. Since that
date `apply_plan` writes the note itself; this script writes it on the roots
migrated BEFORE, through the very same `main.write_shared_faturamento_note`.

Read-only on Redmine (one GET per migrated root, plus one per candidate
partner). Dry-run by default; `--apply` writes the notes, after "sim". Re-runs
are safe: the note carries `rdmshared:<faturamento id>` and is never written
twice on the same project.

    python link_shared_faturamentos.py              # list, write nothing
    python link_shared_faturamentos.py --apply      # write, after "sim"
    python link_shared_faturamentos.py --apply --yes
"""

from __future__ import annotations

import argparse
import sys

from clients.errors import ApiError
from clients.glpi import GlpiClient
from clients.redmine import RedmineClient, relation_partner_id
from config.settings import DEFAULT_DB_PATH, TRACKER_FATURAMENTO, ConfigError, load_settings
from main import write_shared_faturamento_note
from report import messages
from store.db import MigrationStore


def find_shared(redmine: RedmineClient, store: MigrationStore, roots: list[int]):
    """(root, faturamento id, subject, task id, owner root) for every shared one."""
    found = []
    for position, root in enumerate(roots, 1):
        if position % 250 == 0:
            print(f"  ... {position}/{len(roots)} raízes lidas", flush=True)
        try:
            issue = redmine.fetch_issue(root, include=("relations",))
        except ApiError as exc:
            print(f"  [AVISO] RDM {root} não pôde ser lida: {messages.redact(exc)}")
            continue
        for relation in issue.get("relations") or []:
            partner = relation_partner_id(relation, root)
            if partner is None:
                continue
            task = store.lookup(partner, "ProjectTask")
            if task is None or task.parent_redmine_id in (None, root):
                continue
            # The map alone cannot tell a Faturamento from a plain task of
            # another tree that this root merely `relates` to - read it.
            try:
                other = redmine.fetch_issue(partner, include=())
            except ApiError as exc:
                print(f"  [AVISO] RDM {partner} não pôde ser lida: {messages.redact(exc)}")
                continue
            if (other.get("tracker") or {}).get("id") != TRACKER_FATURAMENTO:
                continue
            found.append(
                (root, partner, str(other.get("subject") or ""),
                 task.glpi_id, int(task.parent_redmine_id))
            )
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH))
    args = parser.parse_args()

    try:
        settings = load_settings()
    except ConfigError as exc:
        print(exc)
        return 2
    messages.register_secrets(settings.secret_values())

    store = MigrationStore(args.db)
    roots = [
        int(r[0]) for r in store._conn.execute(
            "SELECT redmine_id FROM migration_map WHERE glpi_itemtype = 'Project' "
            "ORDER BY redmine_id DESC"
        )
    ]
    print(f"Lendo as relações de {len(roots)} raízes migradas no Redmine...")
    with RedmineClient(settings.redmine_url, settings.redmine_api_key) as redmine:
        shared = find_shared(redmine, store, roots)

    print(f"\n{len(shared)} referência(s) de Faturamento compartilhado:")
    for root, fat, subject, task_id, owner in shared:
        project = store.lookup(root, "Project")
        print(f"  RDM {root} (GLPI {project.glpi_id}) ← Faturamento RDM {fat} "
              f"(tarefa {task_id}, no projeto da RDM {owner})")
    if not shared or not args.apply:
        if shared:
            print("\nSimulação: nada foi gravado. Use --apply para gravar as notas.")
        return 0

    if not args.yes and input('\nDigite "sim" para gravar as notas: ').strip().lower() != "sim":
        print("Cancelado.")
        return 1

    failed = 0
    with GlpiClient(settings.glpi_url, settings.glpi_user_token, settings.glpi_app_token) as glpi:
        glpi.set_active_entity_root()
        for root, fat, subject, task_id, owner in shared:
            project = store.lookup(root, "Project")
            if write_shared_faturamento_note(
                glpi, store, project.glpi_id, fat, subject, task_id, owner
            ) is None:
                failed += 1
    print(f"\nConcluído: {len(shared) - failed} ok, {failed} falha(s).")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
