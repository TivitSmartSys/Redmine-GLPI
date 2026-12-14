"""Tabela de acompanhamento da migração: o que já está no GLPI, item a item.

    python migration_status.py                      # tabela no terminal
    python migration_status.py --out reports/STATUS.md
    python migration_status.py --verify             # confere contra o Redmine (lento)
    python migration_status.py --verify --limit 30  # confere só os 30 mais recentes

Somente leitura. Não escreve no GLPI nem no Redmine, em nenhum modo.

A tabela é GERADA, nunca escrita à mão. Contar estas linhas manualmente já
produziu dois erros no mesmo dia - um em cada direção - e a contagem manual
piora à medida que o lote cresce.

DUAS ARMADILHAS DE LEITURA, medidas em 2026-08-31, estão resolvidas aqui:

1. A rota plana `GET /ProjectTask` devolve ZERO linhas para esta instância
   inteira, mesmo com tarefas existindo e legíveis por id. Por isso as tarefas
   são contadas pelo `migration_map` local e conferidas por id, nunca listando
   o itemtype.
2. A seção 9 do relatório conta as notas da ÁRVORE INTEIRA. Comparar esse
   número com os diários só da issue raiz parece um déficit e não é. Aqui a
   contagem soma projeto + todas as suas tarefas, dos dois lados.

E daí uma terceira, que é a razão de existir a coluna "rastreável": como o GLPI
não lista ProjectTask por nenhuma rota, a única fonte de "quais tarefas são
deste projeto" é o `migration_map` local — que é uma proteção contra queda, NÃO
uma autoridade. Para um projeto migrado antes do banco atual o mapa está vazio,
e aí a contagem correta é DESCONHECIDA, nunca zero. Relatar zero ali produz uma
divergência inventada: foi exatamente o que a primeira versão desta tabela fez
com os projetos 1289 e 1290.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import re
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from batch.selection import REDMINE_PROJECTS, candidate_roots  # noqa: E402
from clients.errors import ApiError  # noqa: E402
from clients.glpi import GlpiClient  # noqa: E402
from clients.redmine import RedmineClient  # noqa: E402
from config.settings import (  # noqa: E402
    DEFAULT_DB_PATH,
    ITEMTYPE_FATURAMENTO,
    SHARED_FATURAMENTO_MARKER_PREFIX,
    MARKER_SOURCES,
    ConfigError,
    load_settings,
)
from report import messages  # noqa: E402
from templates_status_page import PAGE as _PAGE  # noqa: E402
from transform.faturamento import discover_from_relations  # noqa: E402
from transform.tree import Disposition, plan_tree  # noqa: E402

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_CONFIG = 2


@dataclass
class Row:
    """Uma linha da tabela: um projeto migrado."""

    redmine_id: int
    glpi_id: int
    name: str
    entity: str
    created: str
    tasks: int | None  # None = fora do mapa local, portanto desconhecido
    notes: int
    documents: int
    # Preenchidos apenas com --verify; None significa "não conferido".
    expected_tasks: int | None = None
    expected_notes: int | None = None
    expected_documents: int | None = None
    # Tracker da issue raiz. Serve para dizer a qual projeto do Redmine esta
    # raiz pertence, sem uma varredura extra.
    tracker: int | None = None
    # Assunto da issue raiz no Redmine; None quando não foi lido.
    subject: str | None = None
    # Faturamentos ligados por RELAÇÃO a esta raiz que já pertencem ao projeto
    # de outra raiz: [[faturamento, raiz dona], ...]. Ver `_fill_expected`.
    shared: list = field(default_factory=list)

    @property
    def foreign(self) -> bool:
        """Tem marcador, mas o projeto NÃO foi criado por esta migração.

        Medido em 2026-11-12: quatro projetos de produção (484, 945, 1041,
        1043) carregam um marcador que alguém digitou à mão no GLPI. Os quatro
        se chamam "RDM <n> - ...", com o próprio número, enquanto esta
        migração dá ao projeto exatamente o assunto da issue. As duas
        condições juntas, nunca uma só: um assunto editado no Redmine depois da
        migração não pode transformar um projeto nosso em alheio, e um assunto
        que cita outro chamado ("RDM 18291 - Cascavel", em RDM 18557) também
        não. Sem o assunto lido, a resposta é "nosso" - o lado que não
        esconde nada.
        """
        if self.subject is None:
            return False
        if self.name.strip() == self.subject.strip():
            return False
        own_number = re.compile(rf"\bRDM\s*{int(self.redmine_id)}\b", re.IGNORECASE)
        return own_number.search(self.name) is not None

    @property
    def traceable(self) -> bool:
        """O mapa local conhece esta árvore? Se não, não há o que comparar."""
        return self.tasks is not None

    @property
    def verified(self) -> bool:
        return self.expected_tasks is not None and self.traceable

    @property
    def matches(self) -> bool:
        return (
            self.tasks == self.expected_tasks
            and self.notes == self.expected_notes
            and self.documents == self.expected_documents
        )

    @property
    def status(self) -> str:
        if not self.traceable:
            return "sem mapa"
        if not self.verified:
            return "—"
        return "OK" if self.matches else "DIVERGE"


def task_ids_for(conn: sqlite3.Connection, redmine_ids: list[int]) -> list[int]:
    """Tarefas GLPI de uma árvore, pelo mapa local.

    Pelo mapa e não por listagem: ver a armadilha 1 no topo do arquivo.
    """
    if not redmine_ids:
        return []
    placeholders = ",".join("?" * len(redmine_ids))
    rows = conn.execute(
        "SELECT glpi_id FROM migration_map "
        f"WHERE glpi_itemtype = 'ProjectTask' AND redmine_id IN ({placeholders})",
        redmine_ids,
    ).fetchall()
    return [int(r[0]) for r in rows]


def count_redmine_notes(rows: list[dict]) -> int:
    """Notepad rows that stand for a Redmine note.

    Leaves out the pointer notes of shared Faturamentos (`rdmshared:` first
    line, 2026-11-20): the migration adds them, Redmine has no journal behind
    them, and counting them turned 49 correct projects into "1 / 0" notes.
    """
    return sum(
        1 for row in rows
        if not str(row.get("content") or "").lstrip().startswith(
            SHARED_FATURAMENTO_MARKER_PREFIX
        )
    )


def tree_redmine_ids(conn: sqlite3.Connection, root_id: int) -> list[int]:
    """Ids Redmine da árvore, do mapa local - sem tocar no Redmine.

    Recursivo, e só por linhas de ProjectTask. Corrigido 2026-11-19, depois
    que RDM 17922 apareceu como DIVERGE com 4 / 5 tarefas tendo as cinco no
    GLPI: a consulta antiga descia UM nível (parent = raiz), e RDM 18022 é
    neta (17922 → 17967 → 18022). Ela também recolhia os ids de linhas
    Document e Notepad - que têm a issue como pai mas são ids de ANEXO e de
    JOURNAL, de outro espaço de numeração - e um desses que coincidisse com o
    id de uma tarefa de outra árvore contaria essa tarefa aqui.
    """
    rows = conn.execute(
        "WITH RECURSIVE tree(id) AS ("
        "  SELECT ? "
        "  UNION "
        "  SELECT m.redmine_id FROM migration_map m JOIN tree t "
        "    ON m.parent_redmine_id = t.id "
        "  WHERE m.glpi_itemtype = 'ProjectTask'"
        ") SELECT id FROM tree",
        (int(root_id),),
    ).fetchall()
    return [int(r[0]) for r in rows]


def collect(
    glpi: GlpiClient,
    conn: sqlite3.Connection,
    redmine: RedmineClient | None = None,
    limit: int | None = None,
    verify: bool | None = None,
    workers: int = 1,
    open_clients=None,
) -> list[Row]:
    """Lê o estado atual. Somente GETs, dos dois lados.

    Com `redmine`, a issue raiz de cada linha é sempre lida (um GET barato):
    o tracker alimenta a legenda por projeto e o assunto separa os projetos
    marcados à mão. `verify` - por padrão, "há Redmine" - decide só se a
    árvore inteira é comparada, que é o caro.
    """
    if verify is None:
        verify = redmine is not None
    glpi.set_active_entity_root()

    entities = {}
    try:
        entities = {v: k for k, v in glpi.load_entities().items()}
    except ApiError:
        pass  # nomes de entidade são enfeite; a tabela funciona sem eles

    # Both containers: the inactive 17 still holds the pre-2026-11-12 markers.
    pairs: list[tuple[int, int]] = []
    for itemtype, column in MARKER_SOURCES:
        for row in glpi.iter_all_rows(itemtype):
            marker = str(row.get(column) or "").strip()
            host = int(row.get("items_id") or 0)
            if marker.isdigit() and host:
                pairs.append((int(marker), host))
    pairs.sort(key=lambda p: p[1], reverse=True)
    if limit:
        pairs = pairs[:limit]

    if workers > 1 and open_clients is not None and len(pairs) > workers:
        return _collect_parallel(pairs, conn, entities, verify, workers, open_clients)
    return _read_pairs(glpi, conn, redmine, pairs, entities, verify)


def _collect_parallel(pairs, conn, entities, verify, workers, open_clients) -> list[Row]:
    """The same reads, split over `workers` independent sessions.

    Added 2026-11-21: the final scan of ~5,900 projects ran for ten hours and
    lost everything to an expired session at the end. Each worker opens ITS
    OWN GLPI and Redmine sessions (a requests session is not shared across
    threads) and widens its GLPI session to the entity root, exactly as the
    single-session path does; each reads the local map through its own
    read-only SQLite connection. Every call is still a GET.
    """
    from concurrent.futures import ThreadPoolExecutor

    db_path = conn.execute("PRAGMA database_list").fetchone()[2]
    chunks = [pairs[i::workers] for i in range(workers)]

    def run(chunk):
        local = sqlite3.connect(db_path)
        try:
            with open_clients() as (glpi, redmine):
                glpi.set_active_entity_root()
                return _read_pairs(glpi, local, redmine, chunk, entities, verify)
        finally:
            local.close()

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(run, chunks))
    out = [row for part in results for row in part]
    out.sort(key=lambda r: r.glpi_id, reverse=True)
    return out


def _read_pairs(glpi, conn, redmine, pairs, entities, verify) -> list[Row]:
    out: list[Row] = []
    for redmine_id, glpi_id in pairs:
        try:
            row = _read_one(glpi, conn, redmine, redmine_id, glpi_id, entities, verify)
        except ApiError as exc:
            # Uma leitura perdida não pode custar a varredura inteira. Aconteceu
            # em 2026-08-31: um RemoteDisconnected do GLPI no meio de 684
            # projetos derrubou 45 minutos de leitura e não sobrou nada.
            print(
                f"  [AVISO] RDM {redmine_id} (GLPI {glpi_id}) não pôde ser lido: "
                f"{messages.redact(exc)}",
                file=sys.stderr,
            )
            continue
        if row is not None:
            out.append(row)
    return out


def _read_one(
    glpi: GlpiClient,
    conn: sqlite3.Connection,
    redmine: RedmineClient | None,
    redmine_id: int,
    glpi_id: int,
    entities: dict[int, str],
    verify: bool = True,
) -> Row | None:
    """Uma linha da tabela. Levanta ApiError se o GLPI não responder."""
    project = glpi.get_item("Project", glpi_id)
    if project is None:
        return None

    # Sem linha de Project no mapa, a árvore é invisível para nós: o GLPI
    # não lista ProjectTask por rota nenhuma nesta instância.
    tracked = conn.execute(
        "SELECT 1 FROM migration_map WHERE redmine_id = ? AND glpi_itemtype = 'Project'",
        (redmine_id,),
    ).fetchone() is not None

    tree_ids = tree_redmine_ids(conn, redmine_id) or [redmine_id]
    task_ids = task_ids_for(conn, tree_ids) if tracked else []

    notes = count_redmine_notes(glpi.notepad_rows("Project", glpi_id))
    documents = len(glpi.document_links("Project", glpi_id))
    for task_id in task_ids:
        notes += len(glpi.notepad_rows("ProjectTask", task_id))
        documents += len(glpi.document_links("ProjectTask", task_id))

    entity_id = int(project.get("entities_id") or 0)
    row = Row(
        redmine_id=redmine_id,
        glpi_id=glpi_id,
        name=str(project.get("name") or "").strip(),
        entity=entities.get(entity_id, str(entity_id)),
        created=str(project.get("date_creation") or "")[:19],
        tasks=len(task_ids) if tracked else None,
        notes=notes,
        documents=documents,
    )

    if redmine is not None:
        # O tracker é lido SEMPRE que há Redmine, mesmo sem mapa local:
        # ele diz a qual projeto do Redmine esta raiz pertence, e o painel
        # conta o progresso por projeto. Ler só nas linhas rastreáveis
        # subnotificava o progresso justamente nas linhas que já são as
        # mais opacas - 5 de 5451 em vez de 7, no primeiro teste.
        _fill_tracker(row, redmine)
        if tracked and verify:
            _fill_expected(row, redmine, conn)
    return row


def _fill_tracker(row: Row, redmine: RedmineClient) -> None:
    """A qual tracker (logo, a qual projeto do Redmine) esta raiz pertence,
    e o assunto dela - que é o que separa um projeto nosso de um marcado à mão."""
    try:
        issue = redmine.fetch_issue(row.redmine_id, include=())
    except ApiError:
        return
    row.tracker = (issue.get("tracker") or {}).get("id")
    subject = issue.get("subject")
    row.subject = str(subject) if subject is not None else None


def shared_owner(
    conn: sqlite3.Connection | None, faturamento_id: int, root_id: int
) -> int | None:
    """A raiz dona de um Faturamento que pertence a OUTRO projeto, ou None.

    Uma tarefa do GLPI pertence a um só projeto. Medido 2026-11-20: os
    Faturamentos RDM 15416-15419 estão ligados por relação a DOZE raizes; o
    primeiro projeto migrado (RDM 15415) recebeu as quatro tarefas, e os
    outros onze reaproveitaram-nas pelo mapa local, sem criar cópia. Contar
    essas quatro como esperadas nos outros onze fazia cada um ler "0 / 4"
    tarefas - um DIVERGE sem nada faltando.
    """
    if conn is None:
        return None
    hit = conn.execute(
        "SELECT parent_redmine_id FROM migration_map "
        "WHERE glpi_itemtype = 'ProjectTask' AND redmine_id = ?",
        (int(faturamento_id),),
    ).fetchone()
    if hit is None or hit[0] is None or int(hit[0]) == int(root_id):
        return None
    return int(hit[0])


def _fill_expected(
    row: Row, redmine: RedmineClient, conn: sqlite3.Connection | None = None
) -> None:
    """O que o Redmine diz que deveria existir. Um GET por árvore."""
    try:
        tree = redmine.fetch_tree(row.redmine_id)
    except ApiError:
        return
    # Only what the migration WRITES. An out-of-scope child (and everything
    # under it) is reported and left in Redmine by design, so counting it here
    # turned a correct migration into a DIVERGE nobody could act on. Classified
    # by the very function the plan uses, so the two sides cannot disagree on
    # scope. Its files are still listed - as "fora do escopo" - in the
    # unmigrated-files table. Changed 2026-11-18.
    issues = [
        planned.node.issue
        for planned in plan_tree(tree.root).nodes
        if planned.disposition is not Disposition.SKIPPED
    ]
    # Faturamentos reached by RELATION are tasks of the project too, with their
    # own notes and files, and are not in the tree. Found with the very function
    # the plan uses, so both sides of this comparison agree on what exists.
    # Until 2026-11-18 neither side counted them, and RDM 20438 read "OK" at 4
    # tasks / 10 files while GLPI held 5 / 11.
    try:
        discovery = discover_from_relations(
            redmine, tree.root.issue,
            already_planned=[issue.get("id") for issue in issues],
        )
        # A Faturamento already owned by another root's project is that
        # project's task - with its notes and files - not this one's.
        for issue in discovery.issues:
            owner = shared_owner(conn, int(issue.get("id") or 0), row.redmine_id)
            if owner is None:
                issues.append(issue)
            else:
                row.shared.append([int(issue["id"]), owner])
    except ApiError:
        pass
    row.expected_tasks = len(issues) - 1
    row.expected_notes = sum(
        1
        for issue in issues
        for journal in (issue.get("journals") or [])
        if str(journal.get("notes") or "").strip()
    )
    row.expected_documents = sum(
        len(issue.get("attachments") or []) for issue in issues
    )


def render(rows: list[Row], verified: bool, findings: "Findings | None" = None) -> str:
    """A tabela, em Markdown."""
    foreign = [r for r in rows if r.foreign]
    rows = [r for r in rows if not r.foreign]
    total_tasks = sum(r.tasks or 0 for r in rows)
    untracked = [r for r in rows if not r.traceable]
    total_notes = sum(r.notes for r in rows)
    total_docs = sum(r.documents for r in rows)

    lines = [
        "# Acompanhamento da migração Redmine → GLPI",
        "",
        f"Gerado em {datetime.now():%Y-%m-%d %H:%M:%S} por `migration_status.py`.",
        "Tabela gerada a partir do estado real do GLPI — não editar à mão.",
        "",
        f"**{len(rows)} projetos migrados** · {total_tasks} tarefas · "
        f"{total_notes} notas · {total_docs} documentos",
        "",
    ]

    if untracked:
        lines += [
            f"> {len(untracked)} projeto(s) estão fora do mapa local "
            "(`migration_map`) — migrados antes do banco atual. Para eles a "
            "contagem de tarefas é **desconhecida**, não zero: o GLPI desta "
            "instância não lista `ProjectTask` por rota nenhuma, então sem o "
            "mapa não há como saber quais tarefas pertencem ao projeto. "
            "Notas e arquivos mostrados são só os do próprio projeto.",
            "",
        ]

    if verified:
        divergent = [r for r in rows if r.verified and not r.matches]
        if divergent:
            lines += [
                f"> **{len(divergent)} projeto(s) divergem do Redmine** — ver a "
                "coluna Confere.",
                "",
            ]
        else:
            lines += [
                "> Conferido contra o Redmine: todos os projetos batem "
                "tarefa a tarefa, nota a nota, arquivo a arquivo.",
                "",
            ]
        header = (
            "| RDM | GLPI | Tarefas | Notas | Arquivos | Confere | Entidade | "
            "Criado em | Projeto |"
        )
        sep = "|---:|---:|---:|---:|---:|:---:|---|---|---|"
    else:
        header = "| RDM | GLPI | Tarefas | Notas | Arquivos | Entidade | Criado em | Projeto |"
        sep = "|---:|---:|---:|---:|---:|---|---|---|"

    lines += [header, sep]
    for r in rows:
        name = r.name[:60].replace("|", "\\|")
        if verified:
            tasks = _cell(r.tasks, r.expected_tasks)
            notes = _cell(r.notes, r.expected_notes)
            docs = _cell(r.documents, r.expected_documents)
            lines.append(
                f"| {r.redmine_id} | {r.glpi_id} | {tasks} | {notes} | {docs} | "
                f"{r.status} | {r.entity} | {r.created} | {name} |"
            )
        else:
            lines.append(
                f"| {r.redmine_id} | {r.glpi_id} | {_cell(r.tasks, None)} | "
                f"{r.notes} | {r.documents} | {r.entity} | {r.created} | {name} |"
            )
    lines.append("")

    if foreign:
        lines += [
            f"## Marcados à mão — {len(foreign)} projeto(s) fora desta migração",
            "",
            "Têm o número RDM no campo marcador, mas não foram criados por esta "
            "migração (o nome não é o assunto da issue). O lote os trata como já "
            "migrados e **não** os migra.",
            "",
            "| RDM | GLPI | Entidade | Criado em | Projeto no GLPI |",
            "|---:|---:|---|---|---|",
        ]
        for r in foreign:
            lines.append(
                f"| {r.redmine_id} | {r.glpi_id} | {r.entity} | {r.created} | "
                f"{_md(r.name[:60])} |"
            )
        lines.append("")

    if findings is not None:
        lines += render_findings_md(findings)
    return "\n".join(lines)


def _md(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _cell(actual: int | None, expected: int | None) -> str:
    """`7` quando bate, `5 / 7` quando não, `?` quando não dá para saber."""
    if actual is None:
        return "?"
    if expected is None or actual == expected:
        return str(actual)
    return f"**{actual} / {expected}**"


# A leitura completa com --verify custa dezenas de minutos: um GET de árvore
# por projeto. Guardá-la em disco significa que mudar a APRESENTAÇÃO nunca
# mais exige repetir a LEITURA - foi o que aconteceu em 2026-08-31, quando um
# ajuste no template custou uma varredura inteira, e a repetição dela morreu
# num RemoteDisconnected sem deixar nada.
CACHE_FILENAME = "status-cache.json"
# O padrão do CLI, relativo ao diretório de trabalho. O painel NÃO usa este
# valor: ele grava no diretório de relatórios que lhe foi configurado, que em
# produção fica fora da aplicação porque o diretório dela é somente-leitura.
# Diagnosticado 2026-09-10 - ver `ensure_reports_dir` em web/jobs.py.
REPORTS_DIR = Path("reports")
CACHE_PATH = REPORTS_DIR / CACHE_FILENAME


@dataclass
class Snapshot:
    """Uma leitura completa: as linhas e o CONTEXTO em que foram lidas.

    O contexto viaja junto de propósito. O painel do navegador abre a partir
    do cache, e um denominador de uma medição e um numerador de outra somam
    uma porcentagem que nunca existiu.
    """

    rows: list[Row]
    saved_at: str
    scope: dict[str, tuple[str, int]] | None = None
    imported: int | None = None

    def totals(self) -> dict:
        return progress_totals(self.rows, scope=self.scope, imported=self.imported)


def save_cache(
    rows: list[Row],
    scope: dict[str, tuple[str, int]] | None = None,
    imported: int | None = None,
    path: str | Path | None = None,
) -> None:
    target = Path(path) if path else CACHE_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(
            {"saved_at": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
             "scope": {k: list(v) for k, v in (scope or {}).items()} or None,
             "imported": imported,
             "rows": [vars(r) for r in rows]},
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )


def load_cache(path: str | Path | None = None) -> Snapshot:
    """A última leitura salva. Um cache anterior a esta versão não tem as
    chaves novas, e a ausência delas significa "não medido", nunca zero."""
    source = Path(path) if path else CACHE_PATH
    payload = json.loads(source.read_text(encoding="utf-8"))
    raw_scope = payload.get("scope") or None
    return Snapshot(
        rows=[Row(**item) for item in payload["rows"]],
        saved_at=str(payload.get("saved_at") or "?"),
        scope={k: (v[0], int(v[1])) for k, v in raw_scope.items()} if raw_scope else None,
        imported=payload.get("imported"),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="migration_status.py",
        description=(
            "Tabela de acompanhamento dos projetos já migrados. Somente leitura."
        ),
    )
    parser.add_argument("--out", default=None, help="Grava a tabela neste arquivo .md.")
    parser.add_argument(
        "--from-cache",
        action="store_true",
        help=(
            "Renderiza a partir da última leitura salva, sem tocar no GLPI "
            "nem no Redmine. Use ao mudar só a apresentação."
        ),
    )
    parser.add_argument(
        "--pending-files",
        default=None,
        help="Grava a lista de anexos recusados pelo GLPI neste arquivo .md.",
    )
    parser.add_argument(
        "--html",
        default=None,
        help="Grava o painel HTML neste arquivo (para publicar como página).",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Confere cada árvore contra o Redmine. Lento: um GET por projeto.",
    )
    parser.add_argument(
        "--limit", type=int, default=None, help="Somente os N projetos mais recentes."
    )
    parser.add_argument(
        "--workers", type=int, default=1,
        help="Leituras em paralelo, cada uma com a sua sessão (ex.: 4). Somente GETs.",
    )
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help=messages.CLI_HELP_DB)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        except (AttributeError, ValueError):  # pragma: no cover
            pass

    args = build_parser().parse_args(argv)
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(messages.CONFIG_MISSING_VARS.format(names=str(exc)), file=sys.stderr)
        return EXIT_CONFIG
    messages.register_secrets(settings.secret_values())

    # A lista de pendências nasce só dos relatórios em disco. Quando é a única
    # coisa pedida, não há motivo para abrir sessão com o GLPI nem ler o
    # Redmine: sai na hora e funciona offline.
    only_pending = args.pending_files and not (args.out or args.html or args.verify)
    if only_pending:
        # Só as execuções que o ledger conhece - ver o bloco de pendências.
        pend = scan_pending_files(REPORTS_DIR, ledger_runs(args.db) or set())
        path = Path(args.pending_files)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_pending(pend), encoding="utf-8")
        print(f"Pendências salvas em {path} ({len(pend)} arquivo(s)).")
        return EXIT_OK

    if args.from_cache:
        if not CACHE_PATH.exists():
            print(f"Sem leitura salva em {CACHE_PATH}.", file=sys.stderr)
            return EXIT_FAILED
        snapshot = load_cache()
        rows = snapshot.rows
        print(f"Renderizando de {CACHE_PATH} ({len(rows)} projetos), sem ler o GLPI.")
        findings = collect_findings(args.db, REPORTS_DIR, {r.redmine_id for r in rows})
        _emit(args, snapshot, verified=any(r.verified for r in rows), findings=findings,
              links=page_links(settings.glpi_url, settings.redmine_url))
        return EXIT_OK

    conn = sqlite3.connect(args.db)
    try:
        with GlpiClient(
            settings.glpi_url, settings.glpi_user_token, settings.glpi_app_token
        ) as glpi, RedmineClient(
            settings.redmine_url, settings.redmine_api_key
        ) as redmine:
            # O Redmine entra sempre: a raiz de cada linha dá o tracker (a
            # legenda por projeto) e o assunto (quem foi marcado à mão).
            # --verify decide só a comparação árvore a árvore, que é a cara.
            @contextlib.contextmanager
            def open_clients():
                with GlpiClient(
                    settings.glpi_url, settings.glpi_user_token, settings.glpi_app_token
                ) as g, RedmineClient(settings.redmine_url, settings.redmine_api_key) as r:
                    yield g, r

            rows = collect(
                glpi, conn, redmine, limit=args.limit, verify=args.verify,
                workers=args.workers, open_clients=open_clients,
            )
            # O Redmine é aberto mesmo sem --verify, e só por causa do
            # denominador: uma porcentagem sobre um total transcrito erra em
            # silêncio e piora sozinha. Custa ~100 s; --verify continua sendo
            # quem paga o caro, que é comparar árvore por árvore.
            print("Medindo o escopo no Redmine (uma varredura por projeto)...")
            scope = measure_scope(redmine)
            imported = measure_imported(glpi, rows)
    except ApiError as exc:
        print(messages.redact(exc), file=sys.stderr)
        return EXIT_FAILED
    except KeyboardInterrupt:
        print(messages.CLI_INTERRUPTED, file=sys.stderr)
        return EXIT_FAILED
    finally:
        conn.close()

    findings = collect_findings(args.db, REPORTS_DIR, {r.redmine_id for r in rows})
    if args.pending_files:
        pend = findings.pending
        path = Path(args.pending_files)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_pending(pend), encoding='utf-8')
        print(f'Pendências salvas em {path} ({len(pend)} arquivo(s)).')

    save_cache(rows, scope, imported)
    _emit(
        args,
        Snapshot(
            rows=rows,
            saved_at=f"{datetime.now():%Y-%m-%d %H:%M:%S}",
            scope=scope,
            imported=imported,
        ),
        verified=args.verify,
        findings=findings,
        links=page_links(settings.glpi_url, settings.redmine_url),
    )
    return EXIT_OK


def _emit(
    args,
    snapshot: Snapshot,
    verified: bool,
    findings: "Findings | None" = None,
    links: dict[str, str] | None = None,
) -> None:
    rows = snapshot.rows
    if args.html:
        path = Path(args.html)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_html(rows, snapshot.totals(), findings, links), encoding="utf-8")
        print(f"Painel salvo em {path} ({len(rows)} projetos).")

    text = render(rows, verified=verified, findings=findings)
    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        print(f"Tabela salva em {path} ({len(rows)} projetos).")
    else:
        print(text)




# -- painel HTML -----------------------------------------------------------
#
# A mesma tabela, como página publicável. Fica aqui e não num template solto
# para que a página nunca fique defasada em relação aos números: uma execução
# gera as duas saídas a partir da mesma leitura.

# ÚLTIMO RECURSO, medido em 2026-08-31 e já desatualizado: em 2026-09-09 os
# números reais eram 6 / 183 / 5460. O denominador do painel vem de
# `measure_scope()`, que lê o Redmine na hora; esta constante só responde
# quando a medição não está disponível - um cache antigo, por exemplo.
SCOPE_ROOTS = {
    "operacao-cemig": ("tracker 39", 6),
    "hydro": ("tracker 42", 171),
    "projetos-telecom": ("tracker 14", 5451),
}

# Nomes como "RDM 16950" - o import de 2026-06-06 batizou os projetos assim.
# O número é obrigatório: "RDM" sozinho não identifica chamado nenhum.
_RDM_IN_NAME = re.compile(r"\bRDM\s*\d+", re.IGNORECASE)


def measure_scope(redmine) -> dict[str, tuple[str, int]]:
    """Quantas raízes cada projeto do Redmine tem AGORA.

    O Redmine é um sistema vivo. Entre 2026-08-31 e 2026-09-09 a HYDRO foi de
    171 para 183 raízes e a Telecom de 5451 para 5460 - 21 raízes que um
    denominador transcrito simplesmente não enxerga, e o erro só cresce. Custa
    uma varredura de ~100 s (a Telecom são 55 páginas de 100 issues), contra
    horas do resto da leitura; é barato pelo que compra.
    """
    medido: dict[str, tuple[str, int]] = {}
    for ident, tracker in REDMINE_PROJECTS.items():
        roots = candidate_roots(redmine, tracker, project_id=ident)
        medido[ident] = (f"tracker {tracker}", len(roots))
    # Menor primeiro: a legenda fica legível e a ordem não depende do dict.
    return dict(sorted(medido.items(), key=lambda kv: kv[1][1]))


def count_imported(projects: list[dict], marked_hosts: set[int]) -> int:
    """Projetos com "RDM <n>" no nome que NÃO vieram desta migração.

    Contar pelo nome sozinho superestima: assuntos reais do Redmine citam
    outros chamados, e RDM 18557 - migrado por esta ferramenta - chama-se
    "RDM 18291 - Cascavel | 3 instalações de rádio". O que separa os dois
    conjuntos é o marcador, não o nome, então quem hospeda um marcador sai
    da conta por construção.
    """
    return sum(
        1
        for project in projects
        if int(project.get("id") or 0) not in marked_hosts
        and _RDM_IN_NAME.search(str(project.get("name") or ""))
    )


def measure_imported(glpi: GlpiClient, rows: list[Row]) -> int:
    """O mesmo número, lido da instância. Uma leitura paginada, ~1 s."""
    projects = glpi.iter_all_rows("Project")
    return count_imported(projects, {r.glpi_id for r in rows})


def progress_totals(
    rows: list[Row],
    scope: dict[str, tuple[str, int]] | None = None,
    imported: int | None = None,
) -> dict:
    """Números do cabeçalho do painel, derivados das linhas lidas.

    `scope` é o que foi medido no Redmine nesta execução; sem ele a constante
    ainda responde, para que a página funcione a partir de um cache antigo.
    `imported` fica None quando não foi medido - e None imprime "?", nunca 0,
    pela mesma razão que a coluna "sem mapa" existe.
    """
    scope_rows = scope if scope else SCOPE_ROOTS
    # Projetos marcados à mão não são progresso desta migração: entram só no
    # seu próprio número, nunca no numerador da barra.
    ours = [r for r in rows if not r.foreign]
    return {
        "projects": len(ours),
        "foreign": len(rows) - len(ours),
        "tasks": sum(r.tasks or 0 for r in ours),
        "notes": sum(r.notes for r in ours),
        "documents": sum(r.documents for r in ours),
        "diverging": sum(1 for r in ours if r.verified and not r.matches),
        "untracked": sum(1 for r in ours if not r.traceable),
        "scope": sum(n for _, n in scope_rows.values()),
        "scope_rows": scope_rows,
        "imported": imported,
    }


def _esc(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _shared_cell(cell: str, shared: list) -> str:
    """Acrescenta à célula de tarefas os Faturamentos de outro projeto."""
    if not shared:
        return cell
    owners = sorted({int(o) for _, o in shared})
    title = (
        "Faturamento(s) "
        + ", ".join(f"RDM {int(f)}" for f, _ in shared)
        + " também ligado(s) a esta raiz; a tarefa está no projeto da "
        + ", ".join(f"RDM {o}" for o in owners)
        + " (uma tarefa do GLPI pertence a um só projeto)"
    )
    mark = (
        f' <a class="shared" href="#rdm-{owners[0]}" title="{_esc(title)}">'
        f"+{len(shared)}&nbsp;compart.</a>"
    )
    return cell[: -len("</td>")] + mark + "</td>"


def _html_cell(actual: int | None, expected: int | None) -> str:
    if actual is None:
        return '<td class="num qmark">?</td>'
    if expected is None or actual == expected:
        return f'<td class="num">{actual}</td>'
    return f'<td class="num mismatch">{actual} / {expected}</td>'


# -- por que um projeto diverge ----------------------------------------------
#
# Revisão 2026-11-18. Um DIVERGE dizia "3 / 0 arquivos" e parava aí: quem lia
# tinha de abrir a tabela de arquivos, filtrar pela raiz e deduzir se havia
# algo a fazer. A 5.900 projetos isso não é consultável - e os 937 COELCE/AMPLA
# divergem todos pelo mesmo motivo inofensivo (404 no Redmine), o que
# enterraria os poucos projetos que exigem ação. Cada divergência agora é
# cruzada com o que o relatório de gravação da raiz já diz sobre ela.

DIV_EXPLAINED = "explained"    # every gap accounted for, nothing to do
DIV_ACTION = "action"          # accounted for, and someone has to act
DIV_UNEXPLAINED = "unexplained"  # the reports do not account for the gap


@dataclass
class Divergence:
    state: str
    lines: list[str]
    files: list["Pending"]


def explain_divergence(
    row: Row,
    pending: list["Pending"],
    warnings: list["ApplyWarning"] = (),
) -> Divergence | None:
    """Cruza a divergência de UMA linha com os achados da raiz dela.

    None quando não há divergência a explicar. `pending` e `warnings` são os
    da raiz (já filtrados). Arquivos fora do escopo não entram na conta: o
    esperado também não os conta (ver `_fill_expected`).
    """
    if not row.verified or row.matches:
        return None
    # A shared Faturamento's files belong to its OWNER's project: the expected
    # side leaves them out (`shared_owner`), so the pending side must too -
    # otherwise every linked root lists more missing files than its gap and
    # reads DIVERGE. 48 roots on 2026-11-21, all of them for this reason.
    elsewhere = {int(fat) for fat, _ in (row.shared or [])}
    files = [
        p for p in pending
        if p.kind != KIND_OUT_OF_SCOPE and p.redmine_id not in elsewhere
    ]
    states: list[str] = []
    lines: list[str] = []

    if row.tasks != row.expected_tasks:
        states.append(DIV_UNEXPLAINED)
        lines.append(
            f"Tarefas: {row.tasks} no GLPI, {row.expected_tasks} no Redmine. "
            "Nenhum relatório explica - provavelmente uma subtarefa criada no "
            "Redmine depois da migração. Conferir a árvore no Redmine."
        )

    if row.notes != row.expected_notes:
        note_warnings = [w for w in warnings if w.text.startswith("[AVISO] Nota ")]
        if note_warnings and row.notes < row.expected_notes:
            states.append(DIV_ACTION)
            lines.append(
                f"Notas: {row.notes} no GLPI, {row.expected_notes} no Redmine - "
                f"{len(note_warnings)} recusada(s) na gravação (ver avisos). "
                "Copiar à mão a partir do Redmine."
            )
        else:
            states.append(DIV_UNEXPLAINED)
            lines.append(
                f"Notas: {row.notes} no GLPI, {row.expected_notes} no Redmine. "
                "Nenhuma falha registrada - provavelmente um comentário escrito "
                "no Redmine depois da migração."
            )

    if row.documents != row.expected_documents:
        gap = (row.expected_documents or 0) - row.documents
        gone = sum(1 for p in files if p.kind == KIND_GONE)
        actionable = sum(1 for p in files if p.kind in ACTIONABLE_KINDS)
        if gap != len(files):
            states.append(DIV_UNEXPLAINED)
            lines.append(
                f"Arquivos: {row.documents} no GLPI, {row.expected_documents} no "
                f"Redmine, mas o relatório só lista {len(files)} não migrado(s). "
                "Pode ser um anexo novo no Redmine depois da migração."
            )
        elif actionable:
            states.append(DIV_ACTION)
            lines.append(
                f"Arquivos: {gap} não migrado(s) - {actionable} continua(m) no "
                "Redmine e pode(m) ser enviado(s) à mão"
                + (f"; {gone} já não existe(m) no Redmine (404)." if gone else ".")
            )
        else:
            states.append(DIV_EXPLAINED)
            lines.append(
                f"Arquivos: {gap} não migrado(s), todos removidos do disco do "
                "Redmine (resposta 404). Não há o que enviar."
            )

    for state in (DIV_UNEXPLAINED, DIV_ACTION, DIV_EXPLAINED):
        if state in states:
            return Divergence(state=state, lines=lines, files=files)
    return None  # pragma: no cover - a divergence always appends a state


def _divergences(rows: list[Row], findings: "Findings | None") -> dict[int, Divergence]:
    pending_by_root: dict[int, list[Pending]] = {}
    warnings_by_root: dict[int, list[ApplyWarning]] = {}
    if findings is not None:
        for p in findings.pending:
            pending_by_root.setdefault(p.root_id, []).append(p)
        for w in findings.warnings:
            warnings_by_root.setdefault(w.redmine_id, []).append(w)
    result = {}
    for r in rows:
        div = explain_divergence(
            r, pending_by_root.get(r.redmine_id, []), warnings_by_root.get(r.redmine_id, [])
        )
        if div is not None:
            result[r.redmine_id] = div
    return result


def page_links(glpi_url: str, redmine_url: str) -> dict[str, str]:
    """Bases dos links da página. `GLPI_URL` aponta para `apirest.php`; a
    interface fica um nível acima. `REDMINE_URL` já é o host puro."""
    glpi = glpi_url.rstrip("/")
    if glpi.endswith("/apirest.php"):
        glpi = glpi[: -len("/apirest.php")]
    return {"glpi": glpi, "redmine": redmine_url.rstrip("/")}


def _link(href: str | None, text: str) -> str:
    if not href:
        return text
    return f'<a href="{_esc(href)}" target="_blank" rel="noopener">{text}</a>'


_DIV_PILL = {
    DIV_EXPLAINED: ("is-explained", "nomap", "EXPLICADO"),
    DIV_ACTION: ("is-diverge", "diverge", "AÇÃO"),
    DIV_UNEXPLAINED: ("is-diverge", "diverge", "DIVERGE"),
}

def _kind_pill(kind: str) -> tuple[str, str]:
    """(classe, rótulo) de um tipo de arquivo não migrado. Uma função, e não
    um dict de módulo, porque os KIND_* são definidos mais abaixo."""
    return {
        KIND_FAILED: ("diverge", "falha no envio"),
        KIND_DOWNLOAD: ("diverge", "falha ao baixar"),
        KIND_TOO_BIG: ("diverge", "grande demais"),
        KIND_GONE: ("nomap", "removido do Redmine"),
        KIND_OUT_OF_SCOPE: ("nomap", "fora do escopo"),
    }.get(kind, ("nomap", kind))


def _detail_row(r: Row, div: Divergence, links: dict[str, str] | None) -> str:
    items = "".join(f"<li>{_esc(line)}</li>" for line in div.lines)
    # 404s are counted, not listed (2026-11-21): ~15,900 of them pushed the
    # published page past 16 MB, and there is nothing to do about any of them.
    listed = [p for p in div.files if p.kind != KIND_GONE]
    gone = len(div.files) - len(listed)
    if gone:
        items += (f"<li>{gone} arquivo(s) removido(s) do disco do Redmine (404) - "
                  "nada a enviar; a lista completa está no relatório.</li>")
    files = ""
    if listed:
        file_rows = []
        for p in listed:
            css, label = _kind_pill(p.kind)
            file_rows.append(
                "<tr>"
                f'<td class="name">{_esc(p.filename[:90])}</td>'
                f'<td class="id">{p.redmine_id}</td>'
                f'<td class="num">{_esc(p.size)}</td>'
                f'<td><span class="pill {css}">{label}</span></td>'
                f'<td class="name">{_esc(p.reason[:200])}</td>'
                "</tr>"
            )
        files = (
            '<table class="files"><thead><tr><th>Arquivo</th><th>Item RDM</th>'
            '<th class="num">Tamanho</th><th>Tipo</th><th>Motivo</th></tr></thead>'
            f"<tbody>{''.join(file_rows)}</tbody></table>"
        )
    actions = []
    if links:
        actions.append(_link(
            f"{links['glpi']}/front/project.form.php?id={r.glpi_id}",
            f"Abrir projeto {r.glpi_id} no GLPI ↗",
        ))
        actions.append(_link(
            f"{links['redmine']}/issues/{r.redmine_id}",
            f"Abrir RDM {r.redmine_id} no Redmine ↗",
        ))
    reports = sorted({p.report for p in div.files})
    if reports:
        actions.append(f"Relatório: <code>{_esc(Path(reports[-1]).parent.name)}/"
                       f"{_esc(Path(reports[-1]).name)}</code>")
    return (
        f'<tr class="detail" data-for="{r.redmine_id}" hidden><td colspan="9">'
        f'<ul class="why">{items}</ul>{files}'
        + (f'<div class="actions">{" · ".join(actions)}</div>' if actions else "")
        + "</td></tr>"
    )


def render_html(
    rows: list[Row],
    totals: dict,
    findings: "Findings | None" = None,
    links: dict[str, str] | None = None,
) -> str:
    """`links` = `page_links(...)`; sem ele a página sai sem links externos."""
    foreign = [r for r in rows if r.foreign]
    rows = [r for r in rows if not r.foreign]
    divergences = _divergences(rows, findings)
    body = []
    for r in rows:
        div = divergences.get(r.redmine_id)
        if not r.traceable:
            css, pill, label, state = "is-nomap", "nomap", "sem mapa", "nomap"
        elif div is not None:
            css, pill, label = _DIV_PILL[div.state]
            state = div.state
        elif r.verified:
            css, pill, label, state = "is-ok", "ok", "OK", "ok"
        else:
            css, pill, label, state = "is-ok", "ok", "—", "ok"
        if div is not None:
            status_cell = (
                f'<button type="button" class="pill {pill} toggle" aria-expanded="false" '
                f'title="Ver o motivo">{label} ▸</button>'
            )
        else:
            status_cell = f'<span class="pill {pill}">{label}</span>'
        redmine_href = f"{links['redmine']}/issues/{r.redmine_id}" if links else None
        glpi_href = (
            f"{links['glpi']}/front/project.form.php?id={r.glpi_id}" if links else None
        )
        body.append(
            f'<tr class="{css}" id="rdm-{r.redmine_id}" data-state="{state}">'
            f'<td class="id stripe">{_link(redmine_href, str(r.redmine_id))}</td>'
            f'<td class="num">{_link(glpi_href, str(r.glpi_id))}</td>'
            f"{_shared_cell(_html_cell(r.tasks, r.expected_tasks), r.shared)}"
            f"{_html_cell(r.notes, r.expected_notes)}"
            f"{_html_cell(r.documents, r.expected_documents)}"
            f"<td>{status_cell}</td>"
            f'<td class="ent">{_short_entity(r.entity)}</td>'
            f'<td class="when">{_esc(r.created[:16])}</td>'
            f'<td class="name">{_esc(r.name[:70])}</td>'
            "</tr>"
        )
        if div is not None:
            body.append(_detail_row(r, div, links))

    need_action = sum(1 for d in divergences.values() if d.state != DIV_EXPLAINED)
    explained = len(divergences) - need_action

    # Quantas raízes de cada projeto do Redmine já estão migradas. Vem do
    # tracker da própria raiz, lido junto com a linha - sem varredura extra.
    by_tracker: dict[int, int] = {}
    for r in rows:
        if r.tracker is not None:
            by_tracker[r.tracker] = by_tracker.get(r.tracker, 0) + 1

    legend = []
    for ident, (tracker_label, total) in totals.get("scope_rows", SCOPE_ROOTS).items():
        tracker_id = int(tracker_label.split()[-1])
        n = by_tracker.get(tracker_id, 0)
        tracker = tracker_label
        legend.append(
            '<div class="leg">'
            f'<div class="leg-name"><span class="dot" style="background:var(--{"ok" if n>=total else "unknown"})"></span>'
            f"{_esc(ident)} · {tracker}</div>"
            f'<div class="leg-num">{n} / {total}</div></div>'
        )

    # Os projetos que esta migração NÃO criou. Na produção são ~790 - o import
    # de 2026-06-06, sem marcador nenhum. Quem abre o GLPI vê ~800 projetos com
    # cara de RDM e o painel afirma uma dezena; sem esta linha o painel parece
    # quebrado, e é justamente aqui que ele promete clareza.
    imported = totals.get("imported")
    if imported is None:
        imported_value = "?"
        imported_note = "não medido nesta leitura"
        imported_line = (
            "Projetos alheios a esta migração: <strong>não medido</strong> nesta leitura."
        )
    else:
        imported_value = str(imported)
        imported_note = "import de 2026-06-06, sem marcador"
        imported_line = (
            f"A instância também contém <strong>{imported}</strong> projetos com "
            '"RDM &lt;n&gt;" no nome que <strong>não</strong> vieram desta migração:<br>'
            "são o import de 2026-06-06 e não têm o marcador RDM. "
            "Não entram na contagem acima."
        )

    failed_value, failed_note, pending_value, pending_note = _finding_tiles(findings)

    pct = totals["projects"] / totals["scope"] * 100 if totals["scope"] else 0
    values = {
        "IMPORTED": imported_value,
        "IMPORTED_NOTE": imported_note,
        "NOTE": imported_line,
        "STAMP": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
        "PROJECTS": str(totals["projects"]),
        "SCOPE": str(totals["scope"]),
        "REMAINING": str(totals["scope"] - totals["projects"]),
        "PCT": f"{pct:.2f}",
        "TASKS": str(totals["tasks"]),
        "NOTES": str(totals["notes"]),
        "DOCUMENTS": str(totals["documents"]),
        # The tile counts what needs a person; the harmless ones are named
        # beside it rather than hidden, so the two still add up to the total.
        "DIVERGING": str(need_action),
        "DIVERGING_NOTE": (
            f"exigem ação · + {explained} explicadas (arquivos removidos do Redmine)"
            if divergences else "conferido contra o Redmine"
        ),
        "UNTRACKED": str(totals["untracked"]),
        "FAILED": failed_value,
        "FAILED_NOTE": failed_note,
        "PENDING": pending_value,
        "PENDING_NOTE": pending_note,
        "ROWS": "\n        ".join(body),
        "LEGEND": "\n      ".join(legend),
        "SECTIONS": _findings_html(findings) + _foreign_html(foreign),
    }
    page = _PAGE
    for token, value in values.items():
        page = page.replace(f"%%{token}%%", value)
    return page


def _short_entity(entity: str) -> str:
    return _esc(entity.split(" > ")[-1].upper() if " > " in entity else entity)


def _finding_tiles(findings: "Findings | None") -> tuple[str, str, str, str]:
    """Os dois blocos de números novos. Sem ledger, "?" - nunca zero."""
    if findings is None or not findings.ledger_found:
        return "?", "sem ledger nesta leitura", "?", "sem ledger nesta leitura"
    actionable = sum(1 for p in findings.pending if p.kind in ACTIONABLE_KINDS)
    gone = sum(1 for p in findings.pending if p.kind == KIND_GONE)
    out_of_scope = sum(1 for p in findings.pending if p.kind == KIND_OUT_OF_SCOPE)
    return (
        str(len(findings.failures)),
        f"{len(findings.warnings)} aviso(s) de gravação",
        str(actionable),
        f"a enviar à mão · + {gone} removidos do Redmine · + {out_of_scope} fora do escopo",
    )


def _table(head: list[str], rows: list[str], table_id: str) -> str:
    """Cabeçalho com "#" na frente = coluna numérica (alinhada à direita)."""
    cols = "".join(
        f'<th class="num">{h[1:]}</th>' if h.startswith("#") else f"<th>{h}</th>"
        for h in head
    )
    return (
        f'<div class="scroll"><table id="{table_id}"><thead><tr>{cols}</tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _section(title: str, intro: str, inner: str) -> str:
    return (
        f'<div class="table-head extra"><h2>{title}</h2></div>'
        f'<p class="section-intro">{intro}</p>{inner}'
    )


def _findings_html(findings: "Findings | None") -> str:
    if findings is None:
        return ""
    if not findings.ledger_found:
        return _section(
            "Falhas e arquivos não migrados",
            "Não há ledger de lotes (<code>batch_item</code>) nesta leitura, então "
            "não há como saber o que falhou. Isto <strong>não</strong> quer dizer "
            "que nada falhou.",
            "",
        )
    parts = []

    rows = [
        '<tr class="is-diverge">'
        f'<td class="id stripe">{f.redmine_id}</td>'
        f'<td class="when">{_esc(f.when[:16])}</td>'
        f'<td class="ent">{_esc(f.run_id)}</td>'
        f'<td class="name">{_esc(f.detail[:300])}</td>'
        "</tr>"
        for f in findings.failures
    ]
    parts.append(_section(
        f"Raízes que falharam — {len(findings.failures)}",
        "O último estado de cada raiz no ledger dos lotes é <em>falhou</em> e ela "
        "ainda não tem marcador no GLPI. Um <code>--resume</code> da execução, ou "
        "um novo lote, tenta de novo.",
        _table(["RDM", "Quando", "Execução", "Motivo"], rows, "failures")
        if rows else '<p class="empty">Nenhuma raiz com falha pendente.</p>',
    ))

    rows = [
        '<tr class="is-nomap">'
        f'<td class="id stripe">{w.redmine_id}</td>'
        f'<td class="ent">{_esc(w.run_id)}</td>'
        f'<td class="name">{_esc(w.text[:300])}</td>'
        "</tr>"
        for w in findings.warnings
    ]
    parts.append(_section(
        f"Avisos de gravação — {len(findings.warnings)}",
        "A raiz foi migrada, mas uma parte dela não: uma nota, a linha da aba "
        "Faturamento, o vínculo de um arquivo à sua nota. Arquivos ficam na "
        "tabela seguinte.",
        _table(["RDM", "Execução", "Aviso"], rows, "warnings")
        if rows else '<p class="empty">Nenhum aviso.</p>',
    ))

    rows = []
    gone = [p for p in findings.pending if p.kind == KIND_GONE]
    for p in findings.pending:
        if p.kind == KIND_GONE:
            continue  # counted below, not listed - see _detail_row
        css, label = _kind_pill(p.kind)
        rows.append(
            f'<tr class="{"is-diverge" if css == "diverge" else "is-nomap"}">'
            f'<td class="id stripe">{p.redmine_id}</td>'
            # Same-page link to the project's row, which opens its detail.
            f'<td class="num"><a href="#rdm-{p.root_id}">{p.root_id}</a></td>'
            f'<td class="name">{_esc(p.filename[:90])}</td>'
            f'<td class="num">{_esc(p.size)}</td>'
            f'<td><span class="pill {css}">{label}</span></td>'
            f'<td class="name">{_esc(p.reason[:200])}</td>'
            "</tr>"
        )
    parts.append(_section(
        f"Arquivos não migrados — {len(findings.pending)}",
        "Anexos que não chegaram ao GLPI (a migração nunca escreve na origem). "
        "<strong>Falha no envio</strong>, <strong>falha ao baixar</strong> e "
        "<strong>grande demais</strong> continuam no Redmine e podem ser enviados "
        "à mão. <strong>Removido do Redmine</strong> é um arquivo que o próprio "
        "Redmine já não tem (resposta 404) - não há o que enviar. <strong>Fora do "
        "escopo</strong> pertence a uma issue que não foi migrada. Lido do "
        "relatório de gravação mais recente de cada raiz."
        + (f" Os <strong>{len(gone)}</strong> removidos do Redmine, em "
           f"{len({p.root_id for p in gone})} raízes, não são listados um a um: "
           "não há o que enviar, e a lista completa está no relatório de cada "
           "raiz e em <code>migration_status.py --pending-files</code>." if gone else ""),
        _table(["Item RDM", "#Raiz", "Arquivo", "#Tamanho", "Tipo", "Motivo"],
               rows, "pending")
        if rows else '<p class="empty">Todo anexo encontrado foi enviado.</p>',
    ))
    return "".join(parts)


def _foreign_html(foreign: list[Row]) -> str:
    if not foreign:
        return ""
    rows = [
        '<tr class="is-nomap">'
        f'<td class="id stripe">{r.redmine_id}</td>'
        f'<td class="num">{r.glpi_id}</td>'
        f'<td class="ent">{_short_entity(r.entity)}</td>'
        f'<td class="when">{_esc(r.created[:16])}</td>'
        f'<td class="name">{_esc(r.name[:70])}</td>'
        "</tr>"
        for r in foreign
    ]
    return _section(
        f"Marcados à mão — {len(foreign)} projeto(s) fora desta migração",
        "Têm o número RDM no campo marcador, mas não foram criados por esta "
        "migração: o nome do projeto não é o assunto da issue. O lote os trata "
        "como já migrados e <strong>não</strong> os migra; também não entram na "
        "barra de progresso.",
        _table(["RDM", "#GLPI", "Entidade", "Criado em", "Projeto no GLPI"],
               rows, "foreign"),
    )


# -- falhas, avisos e arquivos não migrados --------------------------------
#
# Decisão do responsável, 2026-08-31: arquivos grandes demais para o
# `post_max_size` do PHP não bloqueiam o lote e serão enviados à mão depois,
# se forem necessários. Para isso é preciso saber QUAIS - e essa informação
# nasce espalhada por um relatório por projeto, o que a 5451 projetos não é
# consultável. Estas funções a reúnem.
#
# Duas fontes, ambas locais e baratas - nenhuma toca o GLPI ou o Redmine:
#   * o ledger dos lotes (`batch_item`) diz quais raízes falharam;
#   * os relatórios de GRAVAÇÃO em disco dizem o que, dentro de uma raiz
#     migrada, não foi: arquivos e avisos.
#
# Os relatórios só contam se a execução está no ledger. Revisado 2026-11-12:
# o diretório local mistura execuções de agosto feitas na instância de TESTE
# com as de produção, e uma lista que as misturasse mandaria enviar à mão
# arquivos de projetos que não existem na produção. É a mesma regra que a
# rota de resumo do painel já seguia (`run_exists`).

KIND_FAILED = "falha"          # GLPI refused the upload or the link
KIND_DOWNLOAD = "download"     # Redmine dropped the download; the file is there
KIND_GONE = "removido"         # Redmine answered 404: the file no longer exists
KIND_TOO_BIG = "grande"
KIND_OUT_OF_SCOPE = "escopo"
# Kinds a person can still act on by hand. A file Redmine answers 404 for is
# not one: measured 2026-11-18, every one of the 937 COELCE/AMPLA roots
# (2015-2017) has its files gone from Redmine's disk, and listing those as
# "send manually" would bury the few files that can actually be sent.
ACTIONABLE_KINDS = (KIND_FAILED, KIND_DOWNLOAD, KIND_TOO_BIG)


def _status_label(key: str) -> str:
    return messages.REPORT_ATTACHMENT_STATUS[key].strip("[]")


# As etiquetas vêm da mesma tabela que o relatório usa para escrevê-las:
# reescrever uma mensagem não pode fazer a lista esvaziar em silêncio.
_FAILED_LABELS = tuple(
    _status_label(k) for k in messages.REPORT_ATTACHMENT_STATUS if k.startswith("failed_")
)
_DOWNLOAD_LABEL = _status_label("failed_download")
_TOO_BIG_LABEL = _status_label("too_big")
_NO_HOST_LABEL = _status_label("no_host")
_ALSO_NOTE_PREFIX = messages.REPORT_ATTACHMENT_ALSO_NOTE.split("{")[0].strip()

_FILE_LINE = re.compile(
    r"^\s+- (?P<name>.+?)\s+\((?P<size>[\d.,]+ [KMG]?B)\)\s+\[(?P<status>[^\]]+)\]\s*$",
)
# Qualquer cabeçalho de item da seção 8: "Projeto", "Tarefa", "Faturamento",
# e "RDM" para a issue fora do escopo. Até 2026-11-12 só os dois primeiros
# casavam, e um arquivo de Faturamento era atribuído à tarefa anterior.
_HOST_LINE = re.compile(r"^  \S+ RDM (?P<rdm>\d+)\b")
_SECTION_LINE = re.compile(r"^\d+\. ")
_REPORT_NAME = re.compile(r"^RDM(?P<rdm>\d+)\.txt$")


@dataclass
class Pending:
    redmine_id: int  # a issue dona do arquivo
    host_label: str
    filename: str
    size: str
    reason: str
    report: str
    kind: str = KIND_FAILED
    root_id: int = 0  # a raiz cujo relatório o listou


@dataclass
class Failure:
    redmine_id: int
    run_id: str
    when: str
    detail: str


@dataclass
class ApplyWarning:
    redmine_id: int
    run_id: str
    text: str


@dataclass
class Findings:
    failures: list[Failure]
    warnings: list[ApplyWarning]
    pending: list[Pending]
    # False quando não há ledger: aí "zero falhas" seria uma invenção.
    ledger_found: bool = True


def _open_readonly(db_path: str | Path) -> sqlite3.Connection | None:
    """O ledger, somente leitura. Um caminho inexistente NÃO cria um banco."""
    path = Path(db_path)
    if not path.is_file():
        return None
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def ledger_runs(db_path: str | Path) -> set[str] | None:
    conn = _open_readonly(db_path)
    if conn is None:
        return None
    try:
        return {str(r[0]) for r in conn.execute("SELECT run_id FROM batch_run")}
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def ledger_failures(db_path: str | Path, migrated: set[int]) -> list[Failure]:
    """Raízes cujo ÚLTIMO estado, em qualquer execução, é `failed`.

    O último, não qualquer um: uma raiz que falhou e foi retomada com sucesso
    não é uma falha. E uma que tem marcador no GLPI hoje também não, mesmo que
    a execução que a migrou não esteja neste ledger.
    """
    conn = _open_readonly(db_path)
    if conn is None:
        return []
    try:
        rows = conn.execute(
            "SELECT issue_id, run_id, state, detail, updated_at FROM batch_item "
            "ORDER BY updated_at, rowid"
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    last: dict[int, tuple] = {}
    for row in rows:
        last[int(row[0])] = row
    return [
        Failure(redmine_id=int(r[0]), run_id=str(r[1]), when=str(r[4] or ""),
                detail=str(r[3] or ""))
        for r in sorted(last.values(), key=lambda r: str(r[4] or ""), reverse=True)
        if r[2] == "failed" and int(r[0]) not in migrated
    ]


def _latest_apply_reports(reports_dir: Path, run_ids: set[str] | None) -> list[Path]:
    """O relatório de gravação mais recente de cada raiz.

    Os ids de execução começam pelo carimbo de data, então a ordem lexical é a
    cronológica e o último visto vence. Simulações ficam de fora: nelas todo
    arquivo grande aparece como não migrado sem que nada tenha sido tentado.
    """
    latest: dict[str, Path] = {}
    for path in sorted(reports_dir.glob("*/RDM*.txt")):
        if run_ids is not None and path.parent.name not in run_ids:
            continue
        try:
            head = path.read_text(encoding="utf-8", errors="replace")[:400]
        except OSError:
            continue
        if messages.REPORT_MODE_APPLY not in head.splitlines():
            continue
        latest[path.name] = path
    return [latest[name] for name in sorted(latest)]


def _parse_report(path: Path) -> tuple[list[Pending], list[ApplyWarning]]:
    match = _REPORT_NAME.match(path.name)
    root = int(match.group("rdm")) if match else 0
    run_id = path.parent.name
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()

    pending: list[Pending] = []
    warnings: list[ApplyWarning] = []
    in_section_8 = False
    host_rdm, host_label = root, ""
    for index, line in enumerate(lines):
        if line == messages.REPORT_SECTION_8:
            in_section_8 = True
            continue
        if in_section_8 and _SECTION_LINE.match(line):
            in_section_8 = False
        if line.startswith(("[AVISO]", "[FALHA]")):
            # Arquivos têm a tabela deles; repetir o aviso aqui contaria duas vezes.
            if not line.startswith("[AVISO] Anexo "):
                warnings.append(ApplyWarning(root, run_id, line.strip()))
            continue
        if not in_section_8:
            continue
        host = _HOST_LINE.match(line)
        if host:
            host_rdm = int(host.group("rdm"))
            host_label = line.strip()[:80]
            continue
        hit = _FILE_LINE.match(line)
        if not hit:
            continue
        status = hit.group("status")
        if status.startswith(_FAILED_LABELS):
            kind = KIND_FAILED
        elif status.startswith(_TOO_BIG_LABEL):
            kind = KIND_TOO_BIG
        elif status.startswith(_NO_HOST_LABEL):
            kind = KIND_OUT_OF_SCOPE
        else:
            continue
        reason = status
        for follow in lines[index + 1 : index + 4]:
            if not follow.startswith("        "):
                break
            text = follow.strip()
            if text and not text.startswith(_ALSO_NOTE_PREFIX) and not text.startswith("[aviso]"):
                reason = text
                break
        if status.startswith(_DOWNLOAD_LABEL):
            kind = KIND_GONE if re.search(r"\b404\b", reason) else KIND_DOWNLOAD
        pending.append(Pending(
            redmine_id=host_rdm, host_label=host_label,
            filename=hit.group("name").strip(), size=hit.group("size"),
            reason=reason, report=str(path), kind=kind, root_id=root,
        ))
    return pending, warnings


def scan_reports(
    reports_dir: str | Path = "reports", run_ids: set[str] | None = None
) -> tuple[list[Pending], list[ApplyWarning]]:
    pending: list[Pending] = []
    warnings: list[ApplyWarning] = []
    for path in _latest_apply_reports(Path(reports_dir), run_ids):
        try:
            p, w = _parse_report(path)
        except OSError:
            continue
        pending += p
        warnings += w
    return pending, warnings


def scan_pending_files(
    reports_dir: str | Path = "reports", run_ids: set[str] | None = None
) -> list[Pending]:
    """Todo anexo que a migração deixou no Redmine - falhas, grandes demais e
    os de issues fora do escopo - do relatório de gravação mais recente."""
    return scan_reports(reports_dir, run_ids)[0]


def collect_findings(
    db_path: str | Path, reports_dir: str | Path, migrated: set[int]
) -> Findings:
    """Falhas, avisos e arquivos, a partir do ledger e dos relatórios locais."""
    runs = ledger_runs(db_path)
    if runs is None:
        return Findings([], [], [], ledger_found=False)
    pending, warnings = scan_reports(reports_dir, runs)
    return Findings(
        failures=ledger_failures(db_path, migrated),
        warnings=drop_repaired_faturamento(db_path, warnings),
        pending=pending,
    )


_FAT_REFUSED = re.compile(r"Faturamento RDM (\d+) foi criada .* recusou a linha do container")


def drop_repaired_faturamento(
    db_path: str | Path, warnings: list["ApplyWarning"]
) -> list["ApplyWarning"]:
    """Leave out a refused Faturamento row that has since been filled.

    2026-11-20: 61 rows refused in the resumed Telecom batch 7 were filled
    afterwards by repair_faturamento_rows.py, which records each row in
    migration_map. The apply report still carries the [AVISO]; listing it would
    send someone to type values that are already in GLPI.
    """
    try:
        conn = sqlite3.connect(str(db_path))
        repaired = {
            int(r[0]) for r in conn.execute(
                "SELECT redmine_id FROM migration_map WHERE glpi_itemtype = ?",
                (ITEMTYPE_FATURAMENTO,),
            )
        }
        conn.close()
    except sqlite3.Error:
        return warnings
    kept = []
    for warning in warnings:
        match = _FAT_REFUSED.search(warning.text)
        if match and int(match.group(1)) in repaired:
            continue
        kept.append(warning)
    return kept


def render_findings_md(findings: Findings) -> list[str]:
    if not findings.ledger_found:
        return [
            "## Falhas e arquivos não migrados",
            "",
            "Sem ledger de lotes nesta leitura — não há como saber o que falhou "
            "(o que **não** quer dizer que nada falhou).",
            "",
        ]
    lines = [f"## Raízes que falharam — {len(findings.failures)}", ""]
    if findings.failures:
        lines += ["| RDM | Quando | Execução | Motivo |", "|---:|---|---|---|"]
        lines += [
            f"| {f.redmine_id} | {f.when[:16]} | {f.run_id} | {_md(f.detail[:200])} |"
            for f in findings.failures
        ]
    else:
        lines.append("Nenhuma raiz com falha pendente.")
    lines += ["", f"## Avisos de gravação — {len(findings.warnings)}", ""]
    if findings.warnings:
        lines += ["| RDM | Execução | Aviso |", "|---:|---|---|"]
        lines += [
            f"| {w.redmine_id} | {w.run_id} | {_md(w.text[:200])} |"
            for w in findings.warnings
        ]
    else:
        lines.append("Nenhum aviso.")
    lines += ["", render_pending(findings.pending, heading="##"), ""]
    return lines


_KIND_LABEL = {
    KIND_FAILED: "falha no envio",
    KIND_DOWNLOAD: "falha ao baixar",
    KIND_TOO_BIG: "grande demais",
    KIND_GONE: "removido do Redmine",
    KIND_OUT_OF_SCOPE: "fora do escopo",
}


def render_pending(items: list[Pending], heading: str = "#") -> str:
    lines = [
        f"{heading} Arquivos não migrados — {len(items)}",
        "",
        f"Gerado em {datetime.now():%Y-%m-%d %H:%M:%S} por `migration_status.py`.",
        "",
        "Anexos que não chegaram ao GLPI — a migração nunca escreve na origem. "
        "*Falha no envio*, *falha ao baixar* e *grande demais* continuam no Redmine "
        "e são candidatos a envio manual: o projeto e as tarefas já existem no "
        "GLPI, falta só o arquivo. *Removido do Redmine* é um arquivo que o "
        "Redmine já não tem (404) — não há o que enviar. *Fora do escopo* "
        "pertence a uma issue que não foi migrada.",
        "",
    ]
    if not items:
        lines += ["Nenhuma pendência: todo anexo encontrado foi enviado.", ""]
        return "\n".join(lines)

    counts = {k: sum(1 for i in items if i.kind == k) for k in _KIND_LABEL}
    lines += [
        f"**{len(items)} arquivo(s)** — "
        + " · ".join(f"{counts[k]} {label}" for k, label in _KIND_LABEL.items()),
        "",
        "| RDM | Raiz | Arquivo | Tamanho | Tipo | Motivo |",
        "|---:|---:|---|---:|---|---|",
    ]
    for item in items:
        lines.append(
            f"| {item.redmine_id} | {item.root_id} | {_md(item.filename)} | "
            f"{item.size} | {_KIND_LABEL.get(item.kind, item.kind)} | "
            f"{_md(item.reason[:90])} |"
        )
    lines.append("")
    return "\n".join(lines)



if __name__ == "__main__":
    raise SystemExit(main())
