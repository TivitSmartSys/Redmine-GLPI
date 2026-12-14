"""Template do painel HTML gerado por migration_status.py.

Substituição por token %%NOME%%, não str.format: a página tem CSS e
JavaScript, e ambos são feitos de chaves. Com format, cada chave teria
de ser duplicada no template - uma armadilha silenciosa que quebra na
primeira linha de script adicionada.
"""

PAGE = r'''<title>Migração Redmine → GLPI</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap">
<style>
  :root {
    --ground:      #EDF0F2;
    --surface:     #FFFFFF;
    --surface-alt: #F5F7F8;
    --line:        #D6DDE1;
    --line-soft:   #E5EAED;
    --ink:         #0F1519;
    --ink-2:       #3A4750;
    --muted:       #64757F;
    --accent:      #0B6E7F;
    --accent-soft: #D8EBEF;
    --ok:          #2F7A57;
    --ok-soft:     #DCEDE4;
    --warn:        #A8461B;
    --warn-soft:   #F6E3D9;
    --unknown:     #7A8894;
    --unknown-soft:#E4E9EC;
    --shadow:      0 1px 2px rgba(15,21,25,.06), 0 8px 24px -12px rgba(15,21,25,.18);

    --sans: "IBM Plex Sans", ui-sans-serif, system-ui, "Segoe UI", Roboto, sans-serif;
    --mono: "IBM Plex Mono", ui-monospace, "SF Mono", Menlo, Consolas, monospace;
  }

  @media (prefers-color-scheme: dark) {
    :root:not([data-theme="light"]) {
      --ground:      #0C1216;
      --surface:     #131B21;
      --surface-alt: #18222A;
      --line:        #27343D;
      --line-soft:   #1E2A32;
      --ink:         #E7EEF1;
      --ink-2:       #B4C3CB;
      --muted:       #8598A3;
      --accent:      #47AEC1;
      --accent-soft: #10333B;
      --ok:          #5FBE8E;
      --ok-soft:     #122E22;
      --warn:        #E08152;
      --warn-soft:   #33190E;
      --unknown:     #8797A2;
      --unknown-soft:#1D272E;
      --shadow:      0 1px 2px rgba(0,0,0,.4), 0 8px 24px -12px rgba(0,0,0,.6);
    }
  }

  :root[data-theme="dark"] {
    --ground:      #0C1216;
    --surface:     #131B21;
    --surface-alt: #18222A;
    --line:        #27343D;
    --line-soft:   #1E2A32;
    --ink:         #E7EEF1;
    --ink-2:       #B4C3CB;
    --muted:       #8598A3;
    --accent:      #47AEC1;
    --accent-soft: #10333B;
    --ok:          #5FBE8E;
    --ok-soft:     #122E22;
    --warn:        #E08152;
    --warn-soft:   #33190E;
    --unknown:     #8797A2;
    --unknown-soft:#1D272E;
    --shadow:      0 1px 2px rgba(0,0,0,.4), 0 8px 24px -12px rgba(0,0,0,.6);
  }

  * { box-sizing: border-box; }

  body {
    background: var(--ground);
    color: var(--ink);
    font-family: var(--sans);
    font-size: 15px;
    line-height: 1.55;
    -webkit-font-smoothing: antialiased;
  }

  .wrap {
    max-width: 1120px;
    margin: 0 auto;
    padding: 40px 24px 72px;
    display: flex;
    flex-direction: column;
    gap: 28px;
  }

  /* ---- header ---- */
  .head { display: flex; flex-direction: column; gap: 10px; }

  .eyebrow {
    font-family: var(--mono);
    font-size: 11px;
    font-weight: 500;
    letter-spacing: .14em;
    text-transform: uppercase;
    color: var(--accent);
  }

  h1 {
    margin: 0;
    font-size: clamp(28px, 4vw, 40px);
    font-weight: 600;
    letter-spacing: -.02em;
    text-wrap: balance;
  }

  .sub {
    margin: 0;
    max-width: 66ch;
    color: var(--ink-2);
  }

  .stamp {
    font-family: var(--mono);
    font-size: 12px;
    color: var(--muted);
  }

  /* ---- progress ---- */
  .panel {
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 10px;
    box-shadow: var(--shadow);
  }

  .progress { padding: 22px 24px 24px; display: flex; flex-direction: column; gap: 18px; }

  .progress-top {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px;
  }

  .progress-figure {
    font-family: var(--mono);
    font-variant-numeric: tabular-nums;
    font-size: 30px;
    font-weight: 600;
    letter-spacing: -.02em;
  }
  .progress-figure span { color: var(--muted); font-weight: 400; font-size: 20px; }

  .progress-label { font-size: 13px; color: var(--muted); }

  .bar {
    height: 10px;
    border-radius: 999px;
    background: var(--surface-alt);
    border: 1px solid var(--line-soft);
    overflow: hidden;
    display: flex;
  }
  .bar i { display: block; height: 100%; background: var(--accent); }

  .legend {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
    gap: 2px;
    border-top: 1px solid var(--line-soft);
    padding-top: 16px;
  }
  .leg { display: flex; flex-direction: column; gap: 4px; padding-right: 16px; }
  .leg-name {
    font-family: var(--mono);
    font-size: 12px;
    color: var(--ink-2);
    display: flex; align-items: center; gap: 7px;
  }
  .dot { width: 8px; height: 8px; border-radius: 2px; flex: none; }
  .leg-num {
    font-family: var(--mono);
    font-variant-numeric: tabular-nums;
    font-size: 17px;
    font-weight: 500;
  }
  .leg-num em { font-style: normal; color: var(--muted); font-weight: 400; font-size: 13px; }

  /* ---- stat tiles ---- */
  .table-head.extra { margin-top: 36px; }
  .section-intro { color: var(--muted); font-size: 13px; margin: 4px 0 12px; max-width: 80ch; }
  .empty { color: var(--muted); font-size: 13px; margin: 4px 0 8px; }
  .tiles {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 12px;
  }
  .tile {
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 10px;
    padding: 16px 18px;
    display: flex; flex-direction: column; gap: 3px;
  }
  .tile-k {
    font-family: var(--mono);
    font-size: 11px;
    letter-spacing: .1em;
    text-transform: uppercase;
    color: var(--muted);
  }
  .tile-v {
    font-family: var(--mono);
    font-variant-numeric: tabular-nums;
    font-size: 26px;
    font-weight: 600;
    letter-spacing: -.02em;
  }
  .tile-n { font-size: 12px; color: var(--muted); }
  .tile.flag { border-color: var(--warn); background: var(--warn-soft); }
  .tile.flag .tile-v, .tile.flag .tile-k { color: var(--warn); }
  .tile.flag .tile-n { color: var(--warn); opacity: .85; }

  /* O que existe na instância mas não pertence a esta migração. Cinza, não
     vermelho: não é uma falha, é contexto que evita ler o painel como quebrado. */
  .tile.grey { border-color: var(--unknown); background: var(--unknown-soft); }
  .tile.grey .tile-v, .tile.grey .tile-k { color: var(--unknown); }
  .tile.grey .tile-n { color: var(--unknown); opacity: .85; }

  /* ---- table ---- */
  .table-head {
    display: flex; flex-wrap: wrap; align-items: baseline; gap: 10px;
    justify-content: space-between;
    padding: 0 2px;
  }
  h2 {
    margin: 0;
    font-size: 17px;
    font-weight: 600;
    letter-spacing: -.01em;
  }
  .hint { font-size: 13px; color: var(--muted); }
  a.shared { font-size: 11px; color: var(--muted); white-space: nowrap; }

  .scroll { overflow-x: auto; border-radius: 10px; border: 1px solid var(--line); background: var(--surface); }

  table { border-collapse: collapse; width: 100%; font-size: 13.5px; }

  thead th {
    position: sticky; top: 0;
    background: var(--surface-alt);
    text-align: left;
    font-size: 11px;
    font-family: var(--mono);
    font-weight: 500;
    letter-spacing: .09em;
    text-transform: uppercase;
    color: var(--muted);
    padding: 11px 12px;
    border-bottom: 1px solid var(--line);
    white-space: nowrap;
  }
  thead th.num { text-align: right; }

  tbody td {
    padding: 10px 12px;
    border-bottom: 1px solid var(--line-soft);
    vertical-align: baseline;
  }
  tbody tr:last-child td { border-bottom: 0; }
  tbody tr:hover td { background: var(--surface-alt); }

  td.id, td.num {
    font-family: var(--mono);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  td.num { text-align: right; }
  td.id { color: var(--ink-2); }

  /* severity stripe: state encoded in form, not only in words */
  td.stripe {
    padding-left: 12px;
    border-left: 3px solid transparent;
  }
  tr.is-ok td.stripe      { border-left-color: var(--ok); }
  tr.is-diverge td.stripe { border-left-color: var(--warn); }
  tr.is-nomap td.stripe   { border-left-color: var(--unknown); }

  .mismatch { color: var(--warn); font-weight: 600; }
  .qmark { color: var(--unknown); }

  .pill {
    display: inline-block;
    font-family: var(--mono);
    font-size: 11px;
    font-weight: 500;
    letter-spacing: .04em;
    padding: 2px 8px;
    border-radius: 999px;
    white-space: nowrap;
  }
  .pill.ok      { background: var(--ok-soft);      color: var(--ok); }
  .pill.diverge { background: var(--warn-soft);    color: var(--warn); }
  .pill.nomap   { background: var(--unknown-soft); color: var(--unknown); }

  td.ent { color: var(--muted); font-size: 12px; white-space: nowrap; }
  td.name { min-width: 260px; }
  td.when { font-family: var(--mono); font-size: 12px; color: var(--muted); white-space: nowrap; }

  /* ---- notes ---- */
  .notes { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 12px; }
  .note {
    background: var(--surface);
    border: 1px solid var(--line);
    border-left: 3px solid var(--accent);
    border-radius: 8px;
    padding: 16px 18px;
  }
  .note.warn { border-left-color: var(--warn); }
  .note.grey { border-left-color: var(--unknown); }
  .note h3 {
    margin: 0 0 6px;
    font-size: 13px;
    font-weight: 600;
    letter-spacing: .01em;
  }
  .note p { margin: 0; font-size: 13px; color: var(--ink-2); }
  .note p + p { margin-top: 8px; }
  .note code {
    font-family: var(--mono);
    font-size: 12px;
    background: var(--surface-alt);
    border: 1px solid var(--line-soft);
    border-radius: 4px;
    padding: 1px 5px;
  }

  footer {
    color: var(--muted);
    font-size: 12.5px;
    border-top: 1px solid var(--line);
    padding-top: 16px;
  }
  footer code { font-family: var(--mono); }

  a { color: var(--accent); }
  a:focus-visible, tr:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

  @media (prefers-reduced-motion: reduce) {
    * { animation: none !important; transition: none !important; }
  }

  /* ---- filtro ---- */
  .filter { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  .filter input[type="search"] {
    font-family: var(--sans);
    font-size: 13px;
    color: var(--ink);
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 7px;
    padding: 7px 11px;
    min-width: 240px;
  }
  .filter input[type="search"]:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 1px;
    border-color: var(--accent);
  }
  .filter button {
    font-family: var(--mono);
    font-size: 11px;
    letter-spacing: .04em;
    color: var(--ink-2);
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 7px;
    padding: 7px 11px;
    cursor: pointer;
  }
  .filter button:hover { border-color: var(--accent); color: var(--accent); }
  .filter button[aria-pressed="true"] {
    background: var(--accent-soft);
    border-color: var(--accent);
    color: var(--accent);
  }
  .filter button:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  tr[hidden] { display: none; }

  /* ---- motivo da divergência ---- */
  tr.is-explained td.stripe { border-left-color: var(--unknown); }
  button.pill.toggle { border: 0; cursor: pointer; }
  button.pill.toggle:hover { filter: brightness(.95); text-decoration: underline; }
  button.pill.toggle:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  tr.detail > td {
    background: var(--surface-alt);
    border-left: 3px solid var(--line);
    padding: 12px 16px 14px 24px;
  }
  tr.detail ul.why { margin: 0 0 10px; padding-left: 18px; color: var(--ink-2); }
  tr.detail ul.why li + li { margin-top: 4px; }
  tr.detail table.files { width: auto; margin: 0 0 10px; font-size: 12.5px; }
  tr.detail table.files th, tr.detail table.files td { padding: 4px 10px 4px 0; }
  tr.detail .actions { font-size: 12.5px; color: var(--muted); }
  tr.detail .actions code { font-family: var(--mono); font-size: 12px; }
  tr.flash td { background: var(--accent-soft); }
</style>

<div class="wrap">

  <header class="head">
    <div class="eyebrow">Acompanhamento · fase 1</div>
    <h1>Migração Redmine → GLPI</h1>
    <p class="sub">
      Estado real lido do GLPI, projeto a projeto. As contagens de tarefas, notas e
      arquivos são conferidas contra a árvore de origem no Redmine — quando os dois
      lados divergem, a tabela mostra <span class="mismatch">o encontrado / o esperado</span>.
    </p>
    <div class="stamp">Gerado em %%STAMP%% por <code>migration_status.py</code></div>
  </header>

  <section class="panel progress">
    <div class="progress-top">
      <div>
        <div class="progress-figure">%%PROJECTS%% <span>/ %%SCOPE%%</span></div>
        <div class="progress-label">raízes migradas · faltam %%REMAINING%% · %%PCT%%%</div>
      </div>
      <div class="progress-label" style="text-align:right">
        %%NOTE%%
      </div>
    </div>

    <div class="bar" role="img" aria-label="%%PROJECTS%% de %%SCOPE%% raízes migradas">
      <i style="width:%%PCT%%%"></i>
    </div>

    <div class="legend">
      %%LEGEND%%
    </div>
  </section>

  <section class="tiles">
    <div class="tile">
      <div class="tile-k">Projetos</div>
      <div class="tile-v">%%PROJECTS%%</div>
      <div class="tile-n">criados por esta migração</div>
    </div>
    <div class="tile">
      <div class="tile-k">Tarefas</div>
      <div class="tile-v">%%TASKS%%</div>
      <div class="tile-n">%%UNTRACKED%% projeto(s) fora da contagem</div>
    </div>
    <div class="tile">
      <div class="tile-k">Notas</div>
      <div class="tile-v">%%NOTES%%</div>
      <div class="tile-n">aba Notas</div>
    </div>
    <div class="tile">
      <div class="tile-k">Arquivos</div>
      <div class="tile-v">%%DOCUMENTS%%</div>
      <div class="tile-n">aba Documentos</div>
    </div>
    <div class="tile flag">
      <div class="tile-k">Divergem</div>
      <div class="tile-v">%%DIVERGING%%</div>
      <div class="tile-n">%%DIVERGING_NOTE%%</div>
    </div>
    <div class="tile flag">
      <div class="tile-k">Falhas</div>
      <div class="tile-v">%%FAILED%%</div>
      <div class="tile-n">%%FAILED_NOTE%%</div>
    </div>
    <div class="tile flag">
      <div class="tile-k">Arquivos não migrados</div>
      <div class="tile-v">%%PENDING%%</div>
      <div class="tile-n">%%PENDING_NOTE%%</div>
    </div>
    <div class="tile grey">
      <div class="tile-k">Fora desta migração</div>
      <div class="tile-v">%%IMPORTED%%</div>
      <div class="tile-n">%%IMPORTED_NOTE%%</div>
    </div>
  </section>

  <div class="table-head">
    <h2>Projetos migrados</h2>
    <div class="filter">
      <input id="q" type="search" placeholder="Filtrar por RDM, nome ou entidade…"
             aria-label="Filtrar a tabela" autocomplete="off">
      <button id="only-action" type="button" aria-pressed="false"
              title="AÇÃO e DIVERGE: alguém precisa olhar">Exigem ação</button>
      <button id="only-diff" type="button" aria-pressed="false"
              title="Inclui EXPLICADO: arquivos que o Redmine já não tem">Todas as divergências</button>
      <span id="count" class="hint"></span>
    </div>
  </div>

  <div class="scroll">
    <table id="projects">
      <thead>
        <tr>
          <th>RDM</th>
          <th class="num">GLPI</th>
          <th class="num">Tarefas</th>
          <th class="num">Notas</th>
          <th class="num">Arquivos</th>
          <th>Confere</th>
          <th>Entidade</th>
          <th>Criado em</th>
          <th>Projeto</th>
        </tr>
      </thead>
      <tbody>
        %%ROWS%%
      </tbody>
    </table>
  </div>

  %%SECTIONS%%

  <section class="notes">
    <div class="note warn">
      <h3>Divergências têm quatro causas — nenhuma é perda silenciosa</h3>
      <p>
        <strong>Arquivo removido do Redmine.</strong> O Redmine lista o anexo,
        mas responde 404 ao baixá-lo: o arquivo já não está no disco dele. É o
        caso de todos os projetos COELCE e AMPLA (2015–2017). O projeto é
        migrado, o arquivo não tem como ser — aparece como
        “removido do Redmine” na tabela de arquivos não migrados.
      </p>
      <p>
        <strong>Arquivo grande demais.</strong> Há dois limites. O do GLPI
        (<code>document_max_size</code>, 25 MB na produção em 2026-11-12) faz a
        migração nem tentar o envio; o <code>post_max_size</code> do PHP pode ser
        menor e recusar depois — na instância de teste, em 2026-08-31, 11,3 MB
        passou e 16,9 MB não. Nos dois casos o arquivo continua no Redmine e
        aparece na tabela de arquivos não migrados.
      </p>
      <p>
        <strong>Conexão caída no download.</strong> Um
        <code>RemoteDisconnected</code> do Redmine derruba um arquivo que, numa
        segunda tentativa, desce sem problema. Nada a ver com tamanho.
      </p>
      <p>
        <strong>O Redmine andou depois da migração.</strong> Esta tabela compara
        o Redmine <em>de agora</em> com o GLPI <em>de agora</em>, e o Redmine é
        um sistema vivo. Uma nota escrita depois que o projeto foi migrado
        aparece aqui como divergência sem que nada tenha falhado — foi o caso de
        RDM 20586, cujo comentário entrou enquanto o lote rodava.
      </p>
    </div>

    <div class="note grey">
      <h3>“Sem mapa” não quer dizer vazio</h3>
      <p>
        Este GLPI <strong>não lista <code>ProjectTask</code> por nenhuma rota</strong> —
        a rota plana devolve zero para a instância inteira mesmo com tarefas
        existindo e legíveis por id. A única fonte de “quais tarefas são deste
        projeto” é o <code>migration_map</code> local, que é proteção contra
        queda, não autoridade.
      </p>
      <p>
        Para um projeto migrado antes do banco atual o mapa está vazio, e aí a
        contagem certa é <strong>desconhecida</strong>, nunca zero. Relatar zero
        ali inventa uma divergência.
      </p>
    </div>

    <div class="note">
      <h3>Datas de criação: dois grupos</h3>
      <p>
        Todo projeto e tarefa criado por esta migração na produção carrega o
        <code>created_on</code> real do Redmine, deslocado para UTC−3 — não a
        data em que foi migrado. Ordenar por “Criado em” ordena pela abertura do
        chamado.
      </p>
    </div>
  </section>

  <footer>
    Tabela gerada, nunca escrita à mão: <code>python migration_status.py --verify --out reports/STATUS.md</code>.
    Somente leitura — não escreve no GLPI nem no Redmine. O Redmine é fonte, jamais destino.
  </footer>

</div>

<script>
  (function () {
    var box = document.getElementById("q");
    var onlyDiff = document.getElementById("only-diff");
    var onlyAction = document.getElementById("only-action");
    var count = document.getElementById("count");
    // Project rows only: a detail row follows its project and is never
    // matched on its own.
    var rows = Array.prototype.slice.call(
      document.querySelectorAll("#projects tbody tr:not(.detail)")
    );
    var total = rows.length;
    var ACTION = { action: 1, unexplained: 1 };
    var ANY_DIFF = { action: 1, unexplained: 1, explained: 1 };

    function detailOf(row) {
      var next = row.nextElementSibling;
      return next && next.classList.contains("detail") ? next : null;
    }

    function setOpen(row, open) {
      var detail = detailOf(row);
      var button = row.querySelector("button.toggle");
      if (!detail || !button) { return; }
      detail.hidden = !open || row.hidden;
      button.setAttribute("aria-expanded", open ? "true" : "false");
      button.textContent = button.textContent.replace(/[▸▾]/, open ? "▾" : "▸");
    }

    function pressed(button) { return button.getAttribute("aria-pressed") === "true"; }

    function apply() {
      var needle = box.value.trim().toLowerCase();
      var wanted = pressed(onlyAction) ? ACTION : pressed(onlyDiff) ? ANY_DIFF : null;
      var shown = 0;
      rows.forEach(function (row) {
        var detail = detailOf(row);
        var text = row.textContent + (detail ? " " + detail.textContent : "");
        var matchesText = !needle || text.toLowerCase().indexOf(needle) !== -1;
        var matchesState = !wanted || wanted[row.getAttribute("data-state")];
        var visible = matchesText && matchesState;
        row.hidden = !visible;
        if (detail) {
          var open = row.querySelector("button.toggle").getAttribute("aria-expanded") === "true";
          detail.hidden = !visible || !open;
        }
        if (visible) { shown += 1; }
      });
      count.textContent =
        shown === total ? total + " projetos" : shown + " de " + total + " projetos";
    }

    function toggleFilter(button, other) {
      var on = pressed(button);
      button.setAttribute("aria-pressed", on ? "false" : "true");
      other.setAttribute("aria-pressed", "false");
      apply();
    }

    box.addEventListener("input", apply);
    onlyDiff.addEventListener("click", function () { toggleFilter(onlyDiff, onlyAction); });
    onlyAction.addEventListener("click", function () { toggleFilter(onlyAction, onlyDiff); });

    document.getElementById("projects").addEventListener("click", function (event) {
      var button = event.target.closest("button.toggle");
      if (!button) { return; }
      setOpen(button.closest("tr"), button.getAttribute("aria-expanded") !== "true");
    });

    // "#rdm-20438" - from the unmigrated-files table or a shared link: show
    // that project, open its detail, bring it into view.
    function openFromHash() {
      var match = /^#rdm-(\d+)$/.exec(location.hash);
      if (!match) { return; }
      var row = document.getElementById("rdm-" + match[1]);
      if (!row) { return; }
      if (row.hidden) {
        box.value = "";
        onlyDiff.setAttribute("aria-pressed", "false");
        onlyAction.setAttribute("aria-pressed", "false");
        apply();
      }
      setOpen(row, true);
      row.scrollIntoView({ block: "center" });
      row.classList.add("flash");
      setTimeout(function () { row.classList.remove("flash"); }, 1600);
    }
    window.addEventListener("hashchange", openFromHash);

    apply();
    openFromHash();
  })();
</script>
'''
