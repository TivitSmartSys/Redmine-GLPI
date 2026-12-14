"""O painel mostra o que falhou e o que ficou para trás - revisão 2026-11-12.

Quatro defeitos medidos naquele dia, cada um fixado aqui:

1. Quatro projetos de produção (484, 945, 1041, 1043) carregam um marcador RDM
   digitado à mão. O painel os contava como migrados por esta ferramenta.
2. A lista de envio manual só reconhecia cabeçalhos "Projeto"/"Tarefa": um
   arquivo de Faturamento caía na conta da tarefa anterior.
3. Arquivos acima de `document_max_size` (TOO_BIG) nunca entravam na lista -
   justamente os que precisam ir à mão.
4. A lista lia todo `reports/`, misturando execuções da instância de TESTE
   com as de produção, simulações com gravações, e relatórios velhos com o
   mais recente da mesma raiz.

E o painel não mostrava falha nenhuma: o ledger dos lotes nunca era lido.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import migration_status as status  # noqa: E402
from report import messages  # noqa: E402

S = messages.REPORT_ATTACHMENT_STATUS


def _row(redmine_id, glpi_id, name, subject=None, tracker=14):
    return status.Row(
        redmine_id=redmine_id, glpi_id=glpi_id, name=name, entity="E",
        created="2026-01-01 00:00:00", tasks=0, notes=0, documents=0,
        tracker=tracker, subject=subject,
    )


# -- 1. marcados à mão -------------------------------------------------------


def test_nome_rdm_proprio_diferente_do_assunto_e_alheio():
    assert _row(17648, 484, "RDM 17648 - Projeto VTAL II", "Projeto VTAL II").foreign


def test_nome_igual_ao_assunto_e_nosso():
    assert not _row(20589, 1032, "Instalação de telecom", "Instalação de telecom").foreign


def test_assunto_que_cita_outro_chamado_continua_nosso():
    name = "RDM 18291 - Cascavel | 3 instalações de rádio"
    assert not _row(18557, 900, name, "outro assunto").foreign


def test_assunto_editado_depois_da_migracao_continua_nosso():
    assert not _row(20589, 1032, "Assunto antigo", "Assunto novo").foreign


def test_sem_assunto_lido_e_nosso():
    assert not _row(17648, 484, "RDM 17648 - X", None).foreign


def test_alheios_nao_entram_no_progresso_nem_na_tabela():
    rows = [
        _row(20589, 1032, "A", "A"),
        _row(17648, 484, "RDM 17648 - B", "B"),
    ]
    totals = status.progress_totals(rows)
    assert totals["projects"] == 1
    assert totals["foreign"] == 1

    page = status.render_html(rows, totals)
    projects_table = page.split('id="projects"')[1].split("</table>")[0]
    assert "17648" not in projects_table
    assert "Marcados à mão" in page and "17648" in page


# -- relatórios em disco -----------------------------------------------------


def _report(root: int, mode: str, section8: list[str], tail: list[str] = ()) -> str:
    return "\n".join([
        "=" * 80,
        f"RELATÓRIO DE MIGRAÇÃO — RDM {root}",
        mode,
        "=" * 80,
        "",
        "  Tarefa RDM 99999 — \"uma tarefa da seção 1, que não é a 8\"",
        "",
        messages.REPORT_SECTION_8,
        "-" * 80,
        *section8,
        "",
        messages.REPORT_SECTION_9,
        "-" * 80,
        "  (nenhuma nota)",
        *tail,
        "",
    ])


def _write(base: Path, run: str, root: int, text: str) -> None:
    (base / run).mkdir(parents=True, exist_ok=True)
    (base / run / f"RDM{root}.txt").write_text(text, encoding="utf-8")


SECTION8 = [
    "  Projeto RDM 100 «Raiz» — 3 arquivo(s), 50 MB",
    f"    - grande.pdf  (30.1 MB) {S['too_big']}",
    "        excede o limite do GLPI (25 MB)",
    "    - ok.pdf  (1.0 MB) [enviado — Documento 7]",
    f"    - recusado.msg  (17.1 MB) {S['failed_upload']}",
    "        também vinculado à nota 5",
    "        Erro HTTP 400 em POST /Document: ['ERROR_UPLOAD_FILE_TOO_BIG_POST_MAX_SIZE']",
    "",
    "  Faturamento RDM 101 «NF» — 1 arquivo(s), 1 MB",
    f"    - nf.pdf  (48 KB) {S['failed_download']}",
    "        Falha de conexão com Redmine: RemoteDisconnected",
    "",
    "  NÃO MIGRADOS:",
    "",
    "  RDM RDM 102 «fora» — 1 arquivo(s), 1 MB",
    f"    - fora.xlsx  (12 KB) {S['no_host']}",
    "        issue não migrada para o GLPI",
]

TAIL = [
    "",
    "[AVISO] Anexo 1 de RDM 100 (recusado.msg) não foi migrado: Erro HTTP 400",
    "  O item no GLPI foi mantido; o arquivo continua no Redmine.",
    "",
    "[AVISO] Nota 55 de RDM 100 não foi migrada: Erro HTTP 500",
    "  O item no GLPI foi mantido; a nota continua no Redmine.",
]


def test_le_cada_tipo_de_arquivo_e_o_dono_certo(tmp_path):
    _write(tmp_path, "20261112-100000-aaaaaa", 100,
           _report(100, messages.REPORT_MODE_APPLY, SECTION8, TAIL))
    pending, warnings = status.scan_reports(tmp_path, {"20261112-100000-aaaaaa"})

    got = {(p.filename, p.redmine_id, p.kind) for p in pending}
    assert got == {
        ("grande.pdf", 100, status.KIND_TOO_BIG),
        ("recusado.msg", 100, status.KIND_FAILED),
        # 2: o cabeçalho de Faturamento é reconhecido
        ("nf.pdf", 101, status.KIND_DOWNLOAD),  # Redmine dropped it; the file exists
        ("fora.xlsx", 102, status.KIND_OUT_OF_SCOPE),
    }
    assert all(p.root_id == 100 for p in pending)
    reasons = {p.filename: p.reason for p in pending}
    assert "POST_MAX_SIZE" in reasons["recusado.msg"]  # pula a linha da nota
    assert "25 MB" in reasons["grande.pdf"]

    # O aviso do anexo já está na tabela de arquivos; o da nota não.
    assert [w.text for w in warnings] == [
        "[AVISO] Nota 55 de RDM 100 não foi migrada: Erro HTTP 500"
    ]


def test_simulacao_nao_conta(tmp_path):
    _write(tmp_path, "20261112-100000-aaaaaa", 100,
           _report(100, messages.REPORT_MODE_DRY_RUN, SECTION8, TAIL))
    assert status.scan_reports(tmp_path, {"20261112-100000-aaaaaa"}) == ([], [])


def test_execucao_fora_do_ledger_nao_conta(tmp_path):
    _write(tmp_path, "20260831-100000-teste0", 100,
           _report(100, messages.REPORT_MODE_APPLY, SECTION8))
    assert status.scan_reports(tmp_path, {"20261112-100000-aaaaaa"}) == ([], [])


def test_vale_o_relatorio_de_gravacao_mais_recente_da_raiz(tmp_path):
    _write(tmp_path, "20261110-100000-velho0", 100,
           _report(100, messages.REPORT_MODE_APPLY, SECTION8, TAIL))
    _write(tmp_path, "20261112-100000-novo00", 100,
           _report(100, messages.REPORT_MODE_APPLY, ["  Projeto RDM 100 «Raiz» — 0 arquivo(s), 0 B"]))
    runs = {"20261110-100000-velho0", "20261112-100000-novo00"}
    assert status.scan_reports(tmp_path, runs) == ([], [])


# -- ledger ------------------------------------------------------------------


def _ledger(path: Path, items: list[tuple]) -> None:
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE batch_run (run_id TEXT, label TEXT, started_at TEXT)")
    conn.execute(
        "CREATE TABLE batch_item (run_id TEXT, issue_id INTEGER, state TEXT, "
        "detail TEXT, queued_at TEXT, updated_at TEXT, position INTEGER)"
    )
    for run in {i[0] for i in items}:
        conn.execute("INSERT INTO batch_run VALUES (?, 'x', '')", (run,))
    conn.executemany(
        "INSERT INTO batch_item VALUES (?, ?, ?, ?, '', ?, 0)", items
    )
    conn.commit()
    conn.close()


def test_falha_e_o_ultimo_estado_e_sem_marcador(tmp_path):
    db = tmp_path / "m.db"
    _ledger(db, [
        ("r1", 1, "failed", "recusa A", "2026-11-01T10:00:00"),
        ("r1", 1, "ok", "", "2026-11-01T11:00:00"),         # retomada: não é falha
        ("r1", 2, "failed", "recusa B", "2026-11-01T10:00:00"),
        ("r1", 3, "failed", "recusa C", "2026-11-01T10:00:00"),  # tem marcador hoje
    ])
    failures = status.ledger_failures(db, migrated={3})
    assert [(f.redmine_id, f.detail) for f in failures] == [(2, "recusa B")]


def test_sem_ledger_nao_inventa_zero(tmp_path):
    findings = status.collect_findings(tmp_path / "nao-existe.db", tmp_path, set())
    assert not findings.ledger_found
    assert not (tmp_path / "nao-existe.db").exists()  # a leitura não cria o banco
    page = status.render_html([], status.progress_totals([]), findings)
    assert "sem ledger" in page


def test_pagina_mostra_falhas_e_arquivos(tmp_path):
    db = tmp_path / "m.db"
    run = "20261112-100000-aaaaaa"
    _ledger(db, [(run, 100, "ok", "", "t1"), (run, 200, "failed", "Data too long", "t2")])
    _write(tmp_path / "reports", run, 100,
           _report(100, messages.REPORT_MODE_APPLY, SECTION8, TAIL))
    findings = status.collect_findings(db, tmp_path / "reports", migrated={100})

    page = status.render_html([], status.progress_totals([]), findings)
    assert "Raízes que falharam — 1" in page and "Data too long" in page
    assert "Arquivos não migrados — 4" in page and "nf.pdf" in page
    assert "Avisos de gravação — 1" in page

    md = status.render([], verified=False, findings=findings)
    assert "Data too long" in md and "grande.pdf" in md


def test_404_is_gone_and_not_a_manual_upload(tmp_path):
    """Measured 2026-11-18 on RDM 2109: every COELCE/AMPLA file answers 404.
    Those must not land among the files someone is asked to send by hand."""
    section = [
        "  Projeto RDM 2109 «Velho» — 2 arquivo(s), 1 MB",
        f"    - sumiu.xlsx  (87 KB) {S['failed_download']}",
        "        Erro HTTP 404 em GET http://redmine/attachments/download/5680/sumiu.xlsx",
        f"    - caiu.pdf  (48 KB) {S['failed_download']}",
        "        Falha de conexão com Redmine: RemoteDisconnected",
    ]
    _write(tmp_path, "20261118-100000-aaaaaa", 2109,
           _report(2109, messages.REPORT_MODE_APPLY, section))
    pending, _ = status.scan_reports(tmp_path, {"20261118-100000-aaaaaa"})
    kinds = {p.filename: p.kind for p in pending}
    assert kinds == {"sumiu.xlsx": status.KIND_GONE, "caiu.pdf": status.KIND_DOWNLOAD}

    findings = status.Findings(failures=[], warnings=[], pending=pending)
    value, note = status._finding_tiles(findings)[2:]
    assert value == "1" and "1 removidos do Redmine" in note


# -- por que um projeto diverge (2026-11-18) ---------------------------------


def _verified(docs, expected_docs, tasks=2, expected_tasks=2, notes=1, expected_notes=1):
    row = _row(2109, 1063, "X", "X")
    row.tasks, row.expected_tasks = tasks, expected_tasks
    row.notes, row.expected_notes = notes, expected_notes
    row.documents, row.expected_documents = docs, expected_docs
    return row


def _pend(kind, name="a.pdf"):
    return status.Pending(
        redmine_id=2109, host_label="", filename=name, size="1 KB",
        reason="Erro HTTP 404" if kind == status.KIND_GONE else "recusado",
        report="reports/20261118-100000-aaaaaa/RDM2109.txt", kind=kind, root_id=2109,
    )


def test_sem_divergencia_nao_ha_explicacao():
    assert status.explain_divergence(_verified(3, 3), []) is None


def test_so_404_e_explicado():
    div = status.explain_divergence(
        _verified(0, 3), [_pend(status.KIND_GONE, n) for n in "abc"]
    )
    assert div.state == status.DIV_EXPLAINED
    assert "404" in div.lines[0]


def test_arquivo_recusado_exige_acao():
    div = status.explain_divergence(
        _verified(1, 3), [_pend(status.KIND_GONE), _pend(status.KIND_TOO_BIG, "b")]
    )
    assert div.state == status.DIV_ACTION
    assert "1 continua(m) no Redmine" in div.lines[0]


def test_lacuna_que_o_relatorio_nao_cobre_e_divergencia_real():
    div = status.explain_divergence(_verified(1, 3), [_pend(status.KIND_GONE)])
    assert div.state == status.DIV_UNEXPLAINED


def test_fora_do_escopo_nao_explica_lacuna():
    # O esperado não conta arquivos fora do escopo; eles não podem tapar buraco.
    div = status.explain_divergence(_verified(0, 1), [_pend(status.KIND_OUT_OF_SCOPE)])
    assert div.state == status.DIV_UNEXPLAINED
    assert div.files == []


def test_tarefa_a_mais_no_redmine_pesa_mais_que_404():
    div = status.explain_divergence(
        _verified(0, 1, tasks=2, expected_tasks=3), [_pend(status.KIND_GONE)]
    )
    assert div.state == status.DIV_UNEXPLAINED
    assert len(div.lines) == 2


def test_nota_recusada_na_gravacao_exige_acao():
    warn = status.ApplyWarning(2109, "r", "[AVISO] Nota 55 de RDM 2109 não foi migrada")
    div = status.explain_divergence(_verified(3, 3, notes=0, expected_notes=1), [], [warn])
    assert div.state == status.DIV_ACTION


def test_page_links_sobe_um_nivel_do_apirest():
    links = status.page_links("https://glpi.example/apirest.php/", "https://rdm.example/")
    assert links == {"glpi": "https://glpi.example", "redmine": "https://rdm.example"}


def test_pagina_explica_a_linha_e_leva_aos_dois_sistemas():
    row = _verified(0, 3)
    findings = status.Findings(
        failures=[], warnings=[], pending=[_pend(status.KIND_GONE, n) for n in "abc"]
    )
    links = status.page_links("https://glpi.example/apirest.php", "https://rdm.example")
    page = status.render_html([row], status.progress_totals([row]), findings, links)

    projects = page.split('id="projects"')[1].split("</table>\n")[0]
    assert 'id="rdm-2109"' in projects and 'data-state="explained"' in projects
    assert "EXPLICADO" in projects
    assert 'class="detail" data-for="2109" hidden' in projects
    assert "https://glpi.example/front/project.form.php?id=1063" in projects
    assert "https://rdm.example/issues/2109" in projects
    assert "RDM2109.txt" in projects
    # o tile conta só o que exige ação, e nomeia o resto
    assert "+ 1 explicadas" in page
    # 404s são contados, não listados (2026-11-21: a página passou de 16 MB)
    assert "3 arquivo(s) removido(s) do disco do Redmine (404)" in projects
    assert 'id="pending"' not in page, "só 404s: nenhuma linha a listar"


def test_a_file_to_send_by_hand_still_links_back_to_its_project():
    row = _verified(0, 2)
    findings = status.Findings(
        failures=[], warnings=[],
        pending=[_pend(status.KIND_GONE, "a"), _pend(status.KIND_TOO_BIG, "b")],
    )
    page = status.render_html([row], status.progress_totals([row]), findings)
    pending = page.split('id="pending"')[1]
    assert 'href="#rdm-2109"' in pending
    assert ">b<" in pending and ">a<" not in pending


# -- tree_redmine_ids walks the whole tree, tasks only (2026-11-19) ----------


def _map_db():
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE migration_map (redmine_id INTEGER, glpi_id INTEGER, "
        "glpi_itemtype TEXT, parent_redmine_id INTEGER, status TEXT, ts TEXT)"
    )
    rows = [
        (17922, 2010, "Project", None),
        (17966, 15338, "ProjectTask", 17922),
        (17967, 15339, "ProjectTask", 17922),
        (18022, 15340, "ProjectTask", 17967),  # grandchild
        (17965, 15342, "ProjectTask", 17922),
        (17965, 1326, "PluginFieldsProjecttaskabadefaturamento", None),
        # a Document keyed by ATTACHMENT id 500, which also happens to be the
        # issue id of a task in an unrelated tree
        (500, 9001, "Document", 17922),
        (500, 77777, "ProjectTask", 400),
        (139097, 1934, "Notepad", 17922),
    ]
    conn.executemany(
        "INSERT INTO migration_map VALUES (?,?,?,?, 'ok', '')", rows
    )
    return conn


def test_tree_ids_include_grandchildren():
    ids = set(status.tree_redmine_ids(_map_db(), 17922))
    assert ids == {17922, 17966, 17967, 18022, 17965}


def test_tree_ids_ignore_attachment_and_journal_ids():
    conn = _map_db()
    tasks = status.task_ids_for(conn, status.tree_redmine_ids(conn, 17922))
    assert sorted(tasks) == [15338, 15339, 15340, 15342]
    assert 77777 not in tasks, "an attachment id must not pull in a foreign task"


# -- a Faturamento shared by several roots (2026-11-20) ----------------------


def test_shared_owner_names_the_root_that_holds_the_task():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE migration_map (redmine_id INTEGER, glpi_id INTEGER, "
        "glpi_itemtype TEXT, parent_redmine_id INTEGER, status TEXT, ts TEXT)"
    )
    conn.execute(
        "INSERT INTO migration_map VALUES (15416, 16508, 'ProjectTask', 15415, 'ok', '')"
    )
    assert status.shared_owner(conn, 15416, 15302) == 15415
    assert status.shared_owner(conn, 15416, 15415) is None, "its own task"
    assert status.shared_owner(conn, 99999, 15302) is None, "not migrated yet"
    assert status.shared_owner(None, 15416, 15302) is None


def test_a_shared_faturamento_is_marked_in_the_tasks_cell():
    row = status.Row(
        redmine_id=15302, glpi_id=3273, name="Baterias", entity="e",
        created="2026-11-20", tasks=0, notes=1, documents=5,
        expected_tasks=0, expected_notes=1, expected_documents=5,
        shared=[[15416, 15415], [15417, 15415]],
    )
    assert row.matches
    page = status.render_html([row], status.progress_totals([row]))
    assert "+2&nbsp;compart." in page
    assert 'href="#rdm-15415"' in page


def test_a_repaired_faturamento_warning_is_not_listed(tmp_path):
    db = tmp_path / "m.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE migration_map (redmine_id INTEGER, glpi_id INTEGER, "
        "glpi_itemtype TEXT, parent_redmine_id INTEGER, status TEXT, ts TEXT)"
    )
    conn.execute(
        "INSERT INTO migration_map VALUES (4683, 3069, "
        "'PluginFieldsProjecttaskabadefaturamento', NULL, 'ok', '')"
    )
    conn.commit()
    conn.close()
    text = (
        "[AVISO] A tarefa de Faturamento RDM {n} foi criada (GLPI 1), mas o GLPI "
        "recusou a linha do container 18. Os valores estão no relatório."
    )
    warnings = [
        status.ApplyWarning(4677, "r", text.format(n=4683)),  # repaired
        status.ApplyWarning(4677, "r", text.format(n=4708)),  # still open
    ]
    kept = status.drop_repaired_faturamento(db, warnings)
    assert [w.text for w in kept] == [text.format(n=4708)]


def test_shared_faturamento_pointer_notes_are_not_redmine_notes():
    rows = [
        {"content": "rdmnote:107783\n[Nota migrada do Redmine]"},
        {"content": "rdmshared:15416\n[Faturamento compartilhado] RDM 15416"},
    ]
    assert status.count_redmine_notes(rows) == 1


def test_parallel_collect_reads_every_pair_once_in_its_own_sessions(tmp_path, monkeypatch):
    import contextlib
    import threading

    db = tmp_path / "m.db"
    sqlite3.connect(db).close()
    seen, sessions = [], []
    lock = threading.Lock()

    def fake_read(glpi, conn, redmine, redmine_id, glpi_id, entities, verify=True):
        with lock:
            seen.append((redmine_id, glpi, glpi.widened))
        return status.Row(redmine_id=redmine_id, glpi_id=glpi_id, name="", entity="",
                          created="", tasks=0, notes=0, documents=0)

    monkeypatch.setattr(status, "_read_one", fake_read)

    class G:
        widened = False

        def set_active_entity_root(self):
            self.widened = True

    @contextlib.contextmanager
    def open_clients():
        g = G()
        with lock:
            sessions.append(g)
        yield g, object()

    pairs = [(100 + i, 1000 + i) for i in range(10)]
    rows = status._collect_parallel(pairs, sqlite3.connect(db), {}, True, 3, open_clients)

    assert sorted(r for r, _, _ in seen) == [p[0] for p in pairs], "each pair read once"
    assert len(sessions) == 3
    assert all(w for _, _, w in seen), "every worker session is widened first"
    assert [r.glpi_id for r in rows] == sorted((p[1] for p in pairs), reverse=True)


def test_files_of_a_faturamento_owned_elsewhere_do_not_break_the_explanation():
    """RDM 1700 on 2026-11-21: 0 / 7 files, all 404, but its report also listed
    the 404 file of Faturamento 1717, which lives in RDM 1701's project."""
    row = status.Row(
        redmine_id=1700, glpi_id=6000, name="", entity="", created="",
        tasks=0, notes=0, documents=0,
        expected_tasks=0, expected_notes=0, expected_documents=1,
        shared=[[1717, 1701]],
    )
    gone = dict(size="1 KB", reason="Erro HTTP 404", report="r", kind=status.KIND_GONE,
                root_id=1700)
    pending = [
        status.Pending(1700, "Projeto", "a.msg", **gone),
        status.Pending(1717, "Faturamento RDM 1717", "b.msg", **gone),
    ]
    assert status.explain_divergence(row, pending).state == status.DIV_EXPLAINED
