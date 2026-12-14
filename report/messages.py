"""All user-facing text, in Brazilian Portuguese (PT-BR).

Language rule (spec section 1a): everything the user sees - CLI output, report
body, error messages - is PT-BR. Code identifiers and comments stay in English.
Migrated data (field names, values, statuses) is copied verbatim and never
translated.

Keeping every string here makes it auditable that no English or Polish leaks
into the output, and it is the single place to review wording with the team.
"""

from __future__ import annotations

# The container ids are READ, never transcribed. Every string below that names
# a container interpolates one of these, because the numbers moved once already
# and the text did not follow: the tool was built against a TEST instance that
# numbered them 15 and 26, production numbers them 17 and 18, and on production
# container 15 is somebody else's container ("adicionaltarefamp", on
# ProjectTask) while 26 does not exist. A report that sends the operator to the
# wrong container is worse than one that gives no number at all.
# Fixed 2026-09-10; pinned by tests/test_container_labels.py.
from config.settings import (  # noqa: E402
    CONTAINER_ID_ADDITIONAL_FIELDS as _C_PROJECT,
    CONTAINER_ID_FATURAMENTO as _C_FATURAMENTO,
)

# ---------------------------------------------------------------------------
# Token redaction
# ---------------------------------------------------------------------------
# Tokens must never reach stdout, a log line, an exception message or the report
# file (spec section 13, rule 8). Every secret is registered here once at
# startup; redact() is applied to anything that might echo a request.

_SECRETS: list[str] = []
REDACTED = "***"


def register_secrets(values) -> None:
    """Register secret values that must be scrubbed from any output."""
    for value in values:
        if value and value not in _SECRETS:
            _SECRETS.append(value)


def redact(text: object) -> str:
    """Replace every registered secret in `text` with a placeholder."""
    result = str(text)
    for secret in _SECRETS:
        result = result.replace(secret, REDACTED)
    return result


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
CONFIG_MISSING_VARS = (
    "Configuração ausente. As seguintes variáveis de ambiente não estão "
    "definidas: {names}.\n"
    "Copie o arquivo .env.example para .env e preencha os valores. "
    "O arquivo .env nunca deve ser versionado."
)

CONFIG_REDMINE_URL_INVALID = (
    "REDMINE_URL está incorreta: contém 'apirest.php'. Redmine e GLPI são dois "
    "servidores diferentes — 'apirest.php' pertence somente ao GLPI. "
    "Informe apenas a URL base do Redmine."
)

CONFIG_FILE_UNREADABLE = (
    "Não foi possível ler o arquivo de configuração: {path}"
)

# ---------------------------------------------------------------------------
# Preflight (spec section 9.0)
# ---------------------------------------------------------------------------
PREFLIGHT_HEADER = "== Verificação inicial (preflight) =="

PREFLIGHT_SESSION_OK = "[OK] Sessão GLPI iniciada."

PREFLIGHT_SESSION_FAILED = (
    "[FALHA] Não foi possível iniciar a sessão no GLPI.\n"
    "  Detalhe: {detail}\n"
    "  Verifique GLPI_URL, GLPI_USER_TOKEN e GLPI_APP_TOKEN."
)

# The message above used to cover EVERY ApiError of a run, because main() had a
# single except around the whole session block. It told the operator to check
# tokens that had demonstrably just worked - the session had carried a full
# preflight and a whole plan by then. Split on 2026-09-10; the three causes
# named below are the ones actually measured on this instance and recorded in
# CLAUDE.md, the first of them being the VARCHAR(255) overflow that leaves an
# orphan project behind.
CLI_RUN_FAILED = (
    "[FALHA] A migração parou por causa de uma recusa do GLPI.\n"
    "  Detalhe: {detail}\n"
    "  A sessão já estava aberta, então isto NÃO é problema de token. As\n"
    "  causas medidas nesta instância são: valor longo demais para a coluna\n"
    "  do plugin, campo obrigatório vazio, ou item pai que já não existe."
)

PREFLIGHT_FIELDS_RIGHTS_OK = "[OK] Permissões do plugin Fields confirmadas."

# Wording required by spec section 9.0, item 2.
PREFLIGHT_FIELDS_RIGHTS_MISSING = (
    "[FALHA] O token da API não tem permissão para o plugin Fields — os campos "
    "adicionais não seriam gravados.\n"
    "  Conceda a permissão em: Administração → Perfis → Campos adicionais.\n"
    "  A migração foi interrompida para não criar projetos com campos vazios."
)

PREFLIGHT_FIELDS_CHECK_FAILED = (
    "[FALHA] Não foi possível verificar as permissões do plugin Fields.\n"
    "  Detalhe: {detail}"
)

PREFLIGHT_PROJECTTASK_RIGHT_OK = (
    "[OK] Permissão de gravação nas tarefas de projeto confirmada."
)

# AVISO, não FALHA: sem esta permissão apenas a linha do container de
# Faturamento é
# recusada. A tarefa de Faturamento é criada normalmente e a migração continua
# — um projeto sem Faturamento não é afetado.
PREFLIGHT_PROJECTTASK_RIGHT_MISSING = (
    "[AVISO] O perfil da API não tem permissão de ALTERAR em Tarefas de projeto.\n"
    f"  As linhas do container {_C_FATURAMENTO} (aba Faturamento) serão RECUSADAS pelo GLPI: as "
    "tarefas de Faturamento\n"
    "  são criadas, mas a aba fica vazia e os valores só existem neste relatório.\n"
    "  Conceda a permissão em: Administração → Perfis → [perfil da API] → "
    "Tarefas de projeto → Alterar.\n"
    "  Projetos sem Faturamento não são afetados — a migração continua."
)

# Entities (opened 2026-08-12). The failure below is a HARD STOP: a session
# restricted to one branch cannot see projects filed elsewhere, so the rdmfield
# check would report "not migrated" for projects that exist and the run would
# duplicate them.
PREFLIGHT_ENTITY_SESSION_OK = (
    "[OK] Sessão ampliada para a árvore inteira de entidades ({count} entidades)."
)

PREFLIGHT_ENTITY_SESSION_FAILED = (
    "[FALHA] Não foi possível ampliar a sessão para todas as entidades.\n"
    "  Detalhe: {detail}\n"
    "  Sem isso a sessão enxerga apenas a entidade ativa e suas filhas, e a "
    "verificação de duplicatas\n"
    "  (rdmfield) NÃO encontraria projetos gravados em outras entidades — a "
    "migração criaria cópias."
)

PREFLIGHT_ENTITY_MAP_OK = (
    "[OK] Mapa de entidades: {entities} entidade(s), {clients} cliente(s)."
)

PREFLIGHT_ENTITY_ID_MISMATCH = (
    "[AVISO] O id da planilha não confere com esta instância em "
    "{count} entidade(s):"
)

PREFLIGHT_ENTITY_ID_MISMATCH_LINE = (
    "     {completename}: planilha {id_teste}, aqui {resolved}"
)

PREFLIGHT_ENTITY_ID_MISMATCH_HINT = (
    "     Os ids da planilha são da instância de TESTE. A migração usa o nome "
    "da entidade, não o id,\n"
    "     portanto isto é apenas um aviso — confirme que o mapa continua "
    "correto nesta instância."
)

PREFLIGHT_DROPDOWNS_LOADING = "[..] Carregando os dicionários de listas ({count} no total)…"

PREFLIGHT_DROPDOWN_OK = "     [OK] {itemtype}: {count} valor(es)."

PREFLIGHT_DROPDOWN_EMPTY = (
    "     [AVISO] {itemtype}: dicionário VAZIO no GLPI. Todos os valores deste "
    "campo serão ignorados (com aviso no relatório), pois a migração nunca cria "
    "entradas de dicionário automaticamente."
)

PREFLIGHT_DROPDOWNS_EMPTY_SUMMARY = (
    "[AVISO] {count} de {total} dicionários estão vazios no GLPI. Os campos "
    "correspondentes NÃO serão migrados enquanto os dicionários não forem "
    "preenchidos em: Configurar → Campos adicionais.\n"
    "  Dicionários vazios: {names}"
)

PREFLIGHT_DROPDOWN_FAILED = (
    "     [AVISO] {itemtype}: não foi possível carregar o dicionário "
    "({detail}). Os campos que dependem dele serão ignorados com aviso."
)

# Documents. Warnings only, never a stop: a project whose files fail is still a
# correct project, exactly like the container-26 case above.
PREFLIGHT_DOCUMENT_RIGHT_MISSING = (
    "[AVISO] O perfil da API não tem permissão de CRIAR em Documentos.\n"
    "  Os anexos NÃO serão enviados ao GLPI; eles continuam listados na seção 8 "
    "do relatório.\n"
    "  Conceda a permissão em: Administração → Perfis → [perfil da API] → "
    "Documentos → Criar."
)
PREFLIGHT_DOCUMENT_TYPES_OK = "[OK] Tipos de documento aceitos pelo GLPI: {count}."
PREFLIGHT_DOCUMENT_TYPES_FAILED = (
    "[AVISO] Não foi possível ler glpi_documenttypes ({detail}). O relatório não "
    "poderá avisar sobre extensões recusadas; o envio continua normalmente."
)

PREFLIGHT_REDMINE_OK = "[OK] Redmine respondeu (issue {issue_id} acessível)."

PREFLIGHT_REDMINE_FAILED = (
    "[FALHA] Não foi possível acessar o Redmine.\n"
    "  Detalhe: {detail}\n"
    "  Verifique REDMINE_URL e REDMINE_API_KEY."
)

# The scope of the ROOT was, until 2026-08-19, checked nowhere at all:
# IN_SCOPE_ROOT_TRACKERS was read only by the web UI, so `--issue <qualquer
# coisa>` built a plan for any tracker whatsoever - a Faturamento, a task, a
# dead tracker - and the tree walk turned it into a Project because the root
# always becomes one. The children were the only thing scope ever policed.
PREFLIGHT_ROOT_TRACKER_OUT_OF_SCOPE = (
    "[FALHA] O issue {issue_id} é do tracker {tracker_id} {tracker_name!r}, "
    "que não pode ser a raiz de uma migração.\n"
    "  Trackers aceitos como raiz: {allowed}.\n"
    "  Um tracker de tarefa (18, 40, 41) ou de Faturamento (15) só é migrado "
    "como parte da árvore de um projeto."
)

PREFLIGHT_PASSED = "== Preflight concluído com sucesso. =="

PREFLIGHT_ABORTED = "== Preflight falhou. Nada foi gravado. =="

# ---------------------------------------------------------------------------
# HTTP / API errors
# ---------------------------------------------------------------------------
HTTP_ERROR = "Erro HTTP {status} em {method} {path}: {detail}"

CONNECTION_ERROR = "Falha de conexão com {system}: {detail}"
REDMINE_RETRYING = (
    "  [AVISO] Redmine fechou a conexão (tentativa {attempt} de {total}); "
    "nova tentativa em {wait} s."
)

REDMINE_ISSUE_NOT_FOUND = "Issue {issue_id} não encontrada no Redmine."

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
CLI_DESCRIPTION = (
    "Migra um projeto do Redmine para o GLPI (projeto, tarefas, campos "
    "adicionais e Faturamento). Por padrão executa em modo simulação."
)

CLI_HELP_ISSUE = "Número da issue raiz no Redmine (ex.: 20238)."
CLI_HELP_APPLY = (
    "Grava no GLPI. Sem esta opção nada é gravado (modo simulação padrão)."
)
CLI_HELP_YES = (
    "Confirma a gravação sem perguntar. Só tem efeito junto com --apply; "
    "as duas opções continuam sendo obrigatórias para gravar."
)
CLI_HELP_DB = "Caminho do banco SQLite com o mapa de migração."
CLI_HELP_REPORT = "Caminho do arquivo onde salvar o relatório."
CLI_HELP_SKIP_ATTACHMENTS = (
    "Não migra os anexos (Documentos). Eles continuam listados no relatório, "
    "marcados como ignorados."
)
CLI_HELP_SKIP_NOTES = (
    "Não migra as notas (aba Notas do GLPI). Elas continuam listadas no "
    "relatório, marcadas como ignoradas."
)

CLI_MODE_DRY_RUN = (
    "MODO SIMULAÇÃO (dry-run): nada será gravado no GLPI. "
    "Use --apply para gravar."
)
CLI_MODE_APPLY = "MODO GRAVAÇÃO (--apply): as alterações serão gravadas no GLPI."

CLI_INTERRUPTED = "Operação interrompida pelo usuário. Nada foi gravado."

# ---------------------------------------------------------------------------
# Report (spec section 10)
# ---------------------------------------------------------------------------
REPORT_TITLE = "RELATÓRIO DE MIGRAÇÃO — RDM {issue_id}"
REPORT_MODE_DRY_RUN = "Modo: SIMULAÇÃO — nada será gravado no GLPI"
REPORT_MODE_APPLY = "Modo: GRAVAÇÃO"
REPORT_GENERATED_AT = "Gerado em: {timestamp}"

REPORT_SECTION_1 = "1. O QUE SERÁ CRIADO"
REPORT_SECTION_2 = "2. CAMPOS IGNORADOS — SEM EQUIVALENTE NO GLPI"
REPORT_SECTION_3 = "3. CAMPOS IGNORADOS — SEM VALOR NO REDMINE"
REPORT_SECTION_4 = "4. REFERÊNCIAS NÃO RESOLVIDAS"
REPORT_SECTION_5 = "5. CAMPOS OBRIGATÓRIOS DO GLPI SEM DADOS"
REPORT_SECTION_6 = "6. COLUNAS NUNCA GRAVADAS (por decisão)"
REPORT_SECTION_7 = "7. CONFERÊNCIA DE INTEGRIDADE"
REPORT_SECTION_8 = "8. ANEXOS (Documentos do GLPI)"
REPORT_SECTION_9 = "9. NOTAS (aba Notas do GLPI)"

REPORT_PROJECT_LINE = 'Projeto GLPI: "{name}"'
REPORT_ENTITY_LINE = "  Entidade: {completename} (id {entity_id}) ← Cliente “{client}”"
REPORT_ENTITY_FALLBACK_LINE = (
    "  Entidade: PADRÃO (id {entity_id}) — {reason}"
)
REPORT_ORIGIN_LINE = "  Origem: RDM {issue_id} (tracker {tracker_id} {tracker_name})"
REPORT_TASKS_LINE = "  Tarefas a criar: {count}"
REPORT_FATURAMENTO_LINE = (
    f"  Faturamentos (tarefa tipo Faturamento + container {_C_FATURAMENTO}): {{count}}"
)
REPORT_CORE_HEADER = "  Campos do projeto (glpi_projects):"
REPORT_CONTAINER15_HEADER = f"  Campos adicionais (container {_C_PROJECT}):"
REPORT_NOTHING = "  (nenhum)"

REPORT_SECTION_2_INTRO = (
    "  Campos preenchidos no Redmine que não têm destino no GLPI. "
    "O valor está registrado abaixo para não se perder."
)
REPORT_SECTION_3_INTRO = (
    "  O campo existe nos dois sistemas, mas a origem está vazia. "
    "Nada foi perdido."
)
REPORT_SECTION_4_INTRO = (
    "  Valores presentes no Redmine que não puderam ser convertidos. "
    "O campo foi ignorado — NENHUM valor foi inventado."
)
REPORT_SECTION_5_INTRO = (
    "  O GLPI marca estas colunas como obrigatórias. O efeito de deixá-las "
    "vazias depende do container — veja cada bloco abaixo."
)
# The two blocks behave differently and must never be merged. Container 15
# travels inside POST /Project, where the plugin validates it: a missing value
# REFUSES the project (the ERROR_GLPI_ADD failure of 2026-08-04). Container 26
# is written straight to the container itemtype over REST, a path that never
# reaches validateValues(), so a missing value only leaves the row incomplete.
#
# The wording is CONDITIONAL since 2026-08-19, and the reason is worth keeping.
# MANDATORY_CONTAINER15_COLUMNS is a hard-coded guard, not a live read of the
# plugin's flags, and the flags have been 0 since the 2026-08-07 sweep. Until
# CEMIG entered scope this block never fired in practice - tracker 14 fills all
# five columns - so nobody had to notice the difference. Tracker 39 has no
# source for three of them, and RDM 19074 was written to GLPI project 1292 that
# day with all three empty. Stating "the project WILL be refused" would have
# been a flat falsehood on every one of the six CEMIG projects, and the kind
# that stops someone from running --apply at all.
REPORT_SECTION_5_BLOCKING = (
    "  Container 15 (projeto) — se o GLPI mantiver estas colunas marcadas como "
    "obrigatórias,\n"
    "  o próprio PROJETO é recusado (ERROR_GLPI_ADD). Última verificação: "
    "mandatory = 0 em\n"
    "  todas elas, ou seja, o projeto é gravado com estes campos vazios:"
)
REPORT_NO_SOURCE = "(sem origem no Redmine)"
REPORT_MANDATORY_UNMAPPED = (
    "coluna obrigatória sem mapeamento — preencher à mão no GLPI"
)
REPORT_SECTION_5_NON_BLOCKING = (
    "  Container 26 (faturamento) — a linha é gravada mesmo assim, porém "
    "incompleta. O próprio GLPI recusará salvar a aba à mão até alguém "
    "preencher:"
)

REPORT_INTEGRITY_INTRO = (
    "  Todo campo de origem aparece em exatamente uma categoria acima."
)
REPORT_INTEGRITY_TOTAL = "  Campos de origem analisados : {total}"
REPORT_INTEGRITY_WRITTEN = "    gravados no GLPI          : {count}"
REPORT_INTEGRITY_EMPTY = "    vazios no Redmine         : {count}"
REPORT_INTEGRITY_NO_COUNTERPART = "    sem equivalente no GLPI   : {count}"
REPORT_INTEGRITY_UNRESOLVED = "    não resolvidos            : {count}"
REPORT_INTEGRITY_OK = "  [OK] {parts} = {total} — nenhum campo foi descartado em silêncio."
REPORT_INTEGRITY_FAIL = (
    "  [ERRO] A soma das categorias ({parts}) não confere com o total ({total}). "
    "Isto é um defeito do migrador — não prossiga com --apply."
)

REPORT_TREE_HEADER = "  Árvore (Redmine → GLPI):"
REPORT_TREE_PROJECT = "    #{issue_id} [{tracker}] {subject} → Projeto{glpi}"
REPORT_TREE_TASK = "    #{issue_id} [{tracker}] {subject} → Tarefa{glpi}"
REPORT_TREE_FATURAMENTO = (
    "    #{issue_id} [{tracker}] {subject} → Tarefa tipo Faturamento "
    f"+ container {_C_FATURAMENTO}"
)
REPORT_TREE_SKIPPED = "    #{issue_id} [{tracker}] {subject} → IGNORADO ({reason})"

REPORT_SECTION_SKIPPED = "SUBTAREFAS IGNORADAS — TRACKER FORA DO ESCOPO"
REPORT_SECTION_SKIPPED_INTRO = (
    "  Estas subtarefas NÃO serão criadas no GLPI. O projeto pai é criado "
    "normalmente."
)
REPORT_SKIPPED_LINE = 'IGNORADO subtarefa {tracker} {issue_id} "{subject}" — {reason}'

REPORT_SECTION_RELATIONS = "RELAÇÕES DO REDMINE NÃO MIGRADAS"
REPORT_SECTION_RELATIONS_INTRO = (
    "  Relações horizontais (relates) não fazem parte da hierarquia e nunca "
    "viram tarefas comuns.\n  Somente parceiros do tracker 15 (Faturamento) "
    f"geram uma tarefa tipo Faturamento com linha no container {_C_FATURAMENTO}."
)
REPORT_RELATION_LINE = (
    '  - #{issue_id} [{tracker}] "{subject}" — relação {relation_type}, '
    "não migrada"
)

# ---------------------------------------------------------------------------
# Report section 8 - attachments.
#
# Section 8 keeps its OWN arithmetic. Section 7 proves that every source FIELD
# landed in exactly one bucket; files are not fields, and folding them into that
# total would break the one number the report exists to guarantee.
# ---------------------------------------------------------------------------
REPORT_SECTION_8_INTRO = (
    "  Cada anexo do Redmine vira um Documento do GLPI na aba Documentos do "
    "item\n  correspondente. O que veio junto com uma nota é vinculado TAMBÉM à "
    "nota,\n  sem duplicar o arquivo — um Documento, dois vínculos.\n"
    "  A simulação NÃO baixa nenhum arquivo — nomes e tamanhos vêm dos "
    "metadados da API."
)
REPORT_ATTACHMENT_ALSO_NOTE = "        também vinculado à nota {journal_id}"
REPORT_ATTACHMENT_HOST = "  {label} — {count} arquivo(s), {size}"
REPORT_ATTACHMENT_LINE = "    - {filename}  ({size}) {status}"
REPORT_ATTACHMENT_DETAIL = "        {detail}"
REPORT_ATTACHMENT_WARNING = "        [aviso] {warning}"
REPORT_ATTACHMENT_NONE = "  (nenhum anexo encontrado no Redmine)"
REPORT_ATTACHMENT_SKIPPED_HEADER = "  NÃO MIGRADOS:"

# One label per AttachmentOutcome, in the report's own language.
REPORT_ATTACHMENT_STATUS = {
    "planned": "[a enviar]",
    "uploaded": "[enviado — Documento {glpi_id}]",
    "dedup_glpi": "[já existe no GLPI — Documento {glpi_id}]",
    "dedup_local": "[já registrado no mapa local]",
    "no_host": "[NÃO MIGRADO]",
    "too_big": "[NÃO MIGRADO — arquivo grande demais]",
    "skipped_by_flag": "[IGNORADO — --skip-attachments]",
    "failed_download": "[FALHA ao baixar do Redmine]",
    "failed_upload": "[FALHA ao enviar ao GLPI]",
    "failed_link": "[FALHA ao vincular ao item]",
}

REPORT_ATTACHMENT_HOST_MISSING = (
    "o item de destino não foi criado no GLPI (veja os avisos acima)"
)
# The extra link to the file's own note failed. The document itself is already
# on the project, so this is a lost convenience, never a lost file.
APPLY_ATTACHMENT_NOTE_LINK_FAILED = (
    "[AVISO] O anexo {attachment_id} foi migrado, mas não pôde ser vinculado "
    "também à nota {journal_id}: {detail}\n"
    "  O arquivo está na aba Documentos do item."
)

# Written into Document.comment, so this text lands in the GLPI database and is
# read by people working in GLPI - PT-BR like the rest of the user-facing text.
# The dedup marker is prepended separately and always stays the first line.
DOCUMENT_ORIGIN = "Migrado do Redmine — issue {issue_id}, anexo {attachment_id}"
DOCUMENT_DESCRIPTION = "Descrição no Redmine: {text}"
DOCUMENT_AUTHOR = "Autor: {author} · {created_on}"

REPORT_ATTACHMENT_TOTALS = "  Anexos encontrados no Redmine : {total}"
REPORT_ATTACHMENT_PENDING = "    a enviar                    : {count}"
REPORT_ATTACHMENT_DONE = "    já no GLPI                  : {count}"
REPORT_ATTACHMENT_SKIPPED = "    não migrados                : {count}"
REPORT_ATTACHMENT_FAILED = "    falhas                      : {count}"
REPORT_ATTACHMENT_OK = (
    "  [OK] {parts} = {total} — nenhum anexo foi descartado em silêncio."
)
REPORT_ATTACHMENT_FAIL = (
    "  [ERRO] A soma das categorias ({parts}) não confere com o total ({total}). "
    "Isto é um defeito do migrador."
)

# ---------------------------------------------------------------------------
# Section 9 - notes (Redmine journals -> GLPI Notepad)
#
# Parallel to section 8, never merged with it. Section 7 counts source FIELDS,
# section 8 counts FILES and section 9 counts NOTES; each closes its own
# arithmetic, and mixing any two would break the guarantee the report exists for.
# ---------------------------------------------------------------------------
REPORT_SECTION_9_INTRO = (
    "  Cada nota de texto do Redmine vira uma linha na aba Notas do item\n"
    "  correspondente. O que não tem texto é histórico, não nota: mudança de\n"
    "  status, de campo, ou um arquivo enviado sem comentário. Essas entradas\n"
    "  não geram nota e aparecem apenas no total, agrupadas por item — os\n"
    "  arquivos delas continuam indo para a aba Documentos (seção 8)."
)
REPORT_NOTE_HOST = "  {label} — {count} nota(s) de texto"
REPORT_NOTE_HOST_NO_TEXT = "  {label} — sem notas de texto"
REPORT_NOTE_LINE = "    - nota {journal_id} · {author} · {created_on} {status}"
REPORT_NOTE_TEXT = "        {text}"
REPORT_NOTE_PRIVATE_TAG = "        [nota privada no Redmine]"
REPORT_NOTE_FILES = "        arquivos desta nota: {names}"
REPORT_NOTE_DETAIL = "        {detail}"
REPORT_NOTE_HISTORY_ONLY = (
    "    ({count} entrada(s) de histórico sem texto — nada a migrar)"
)
REPORT_NOTE_NONE = "  (nenhuma nota de texto encontrada no Redmine)"
REPORT_NOTE_SKIPPED_HEADER = "  NÃO MIGRADAS:"

# One label per NoteOutcome, in the report's own language.
REPORT_NOTE_STATUS = {
    "planned": "[a gravar]",
    "written": "[gravada — Nota {glpi_id}]",
    "dedup_glpi": "[já existe no GLPI — Nota {glpi_id}]",
    "dedup_local": "[já registrada no mapa local]",
    "no_host": "[NÃO MIGRADA]",
    "history_only": "[sem texto]",
    "skipped_by_flag": "[IGNORADA — --skip-notes]",
    "failed_write": "[FALHA ao gravar no GLPI]",
}

REPORT_NOTE_HOST_MISSING = (
    "o item de destino não foi criado no GLPI (veja os avisos acima)"
)

# Written into Notepad.content, so this text lands in the GLPI database and is
# read by people working in GLPI - PT-BR like the rest of the user-facing text.
# The dedup marker is prepended separately and always stays the first line.
NOTE_ORIGIN = "Migrado do Redmine — issue {issue_id}, nota {journal_id}"
NOTE_AUTHOR = "Autor: {author} · {created_on}"
NOTE_PRIVATE = "[NOTA PRIVADA no Redmine]"
NOTE_FILES = "Arquivos desta nota: {names}"

REPORT_NOTE_TOTALS = "  Notas encontradas no Redmine  : {total}"
REPORT_NOTE_PENDING = "    a gravar                    : {count}"
REPORT_NOTE_DONE = "    já no GLPI                  : {count}"
REPORT_NOTE_SKIPPED = "    não migradas                : {count}"
REPORT_NOTE_FAILED = "    falhas                      : {count}"
REPORT_NOTE_OK = (
    "  [OK] {parts} = {total} — nenhuma nota foi descartada em silêncio."
)
REPORT_NOTE_FAIL = (
    "  [ERRO] A soma das categorias ({parts}) não confere com o total ({total}). "
    "Isto é um defeito do migrador."
)

# Truncated values. An unnumbered block, like the two below it: the value DID
# reach GLPI, so it stays in the WRITTEN bucket of section 7 and does not get a
# section number of its own. It still needs to be impossible to miss.
REPORT_SECTION_TRUNCATED = "CAMPOS CORTADOS PARA CABER NO GLPI"
REPORT_TRUNCATED_INTRO = (
    "  As colunas de texto do plugin Fields são VARCHAR(255). Um valor maior faz\n"
    "  o GLPI criar o projeto e recusar a linha do container logo depois — o que\n"
    "  deixaria um projeto sem marcador rdmfield. Por isso o valor é cortado.\n"
    "  O texto completo continua no Redmine."
)
REPORT_TRUNCATED_LINE = (
    "  - {column} (origem: {source}) — {original} caracteres cortados para {limit}"
)
REPORT_TRUNCATED_KEPT = "      gravado: {value}"
REPORT_TRUNCATED_LOST = "      perdido: {value}"
REPORT_TRUNCATED_NONE = "  (nenhum)"

# A list value GLPI does not have, written as the entry's `fallback` instead
# (mapping.yml; today only "Tipo do Projeto" -> "Outro", rule of 2026-11-18).
# Unnumbered for the same reason as the block above: the field reached GLPI.
REPORT_SECTION_FALLBACK = "VALORES FORA DA LISTA DO GLPI — GRAVADOS COMO VALOR PADRÃO"
REPORT_FALLBACK_INTRO = (
    "  O valor do Redmine não existe na lista do GLPI. Por regra do responsável\n"
    "  (2026-11-18), o campo recebe o valor padrão em vez de ficar vazio. O valor\n"
    "  original continua no Redmine e fica registrado aqui."
)
REPORT_FALLBACK_LINE = (
    "  - {column} (origem: {source}{origin}): Redmine {original!r} → GLPI {fallback!r}"
)
REPORT_FALLBACK_NONE = "  (nenhum)"

REPORT_SECTION_FATURAMENTO = (
    f"FATURAMENTO (tarefa tipo Faturamento + container {_C_FATURAMENTO})"
)
REPORT_FATURAMENTO_ITEM = '  Faturamento RDM {issue_id} — "{subject}"'
REPORT_FATURAMENTO_TASK_PAYLOAD = "Tarefa (glpi_projecttasks):"
REPORT_FATURAMENTO_ROW_PAYLOAD = f"Linha do container {_C_FATURAMENTO}:"

REPORT_SECTION_TASKS = "TAREFAS (glpi_projecttasks)"
REPORT_TASK_ITEM = '  Tarefa RDM {issue_id} — "{subject}"'
REPORT_TASK_COMMENT = "    comentário gerado:"

REPORT_TREE_FAILURES = (
    "  [AVISO] Não foi possível ler {count} filho(s) no Redmine: {ids}. "
    "Eles não entram na migração."
)
REPORT_TREE_CYCLES = (
    "  [AVISO] Ciclo detectado na árvore; issue(s) já visitada(s): {ids}."
)

# ---------------------------------------------------------------------------
# Deduplication and write path
# ---------------------------------------------------------------------------
DEDUP_ALREADY_MIGRATED = (
    "A issue {issue_id} já foi migrada. Projeto GLPI existente: {glpi_id}.\n"
    "Esta versão não atualiza projetos já migrados — nada foi alterado."
)
DEDUP_LOCAL_HIT = (
    "  [pulado] RDM {issue_id} já consta no mapa local como {itemtype} "
    "{glpi_id}."
)

APPLY_CONFIRM_PROMPT = (
    "Confirma a gravação no GLPI? Digite 'sim' para continuar: "
)
APPLY_CONFIRM_ACCEPT = {"sim", "s", "yes", "y"}
APPLY_CANCELLED = "Gravação cancelada. Nada foi gravado no GLPI."

APPLY_HEADER = "== Gravando no GLPI =="
APPLY_PROJECT_CREATED = "[OK] Projeto criado: GLPI {glpi_id} (RDM {issue_id})."
APPLY_CONTAINER15_WRITTEN = (
    f"[OK] Campos adicionais gravados (container {_C_PROJECT}, linha {{row_id}})."
)
APPLY_TASK_CREATED = "[OK] Tarefa criada: GLPI {glpi_id} (RDM {issue_id})."
APPLY_FATURAMENTO_TASK_CREATED = (
    "[OK] Tarefa de Faturamento criada: GLPI {glpi_id} (RDM {issue_id})."
)
APPLY_FATURAMENTO_CREATED = (
    f"[OK] Linha de Faturamento criada: container {_C_FATURAMENTO} {{row_id}} na tarefa "
    "{task_id} (RDM {issue_id})."
)
# Option 2 of 2026-11-20: a Faturamento linked to several roots lives in the
# project of the first root migrated; every other root gets this pointer note.
SHARED_FATURAMENTO_NOTE = (
    "{marker}\n"
    "[Faturamento compartilhado] RDM {fat_id} — {subject}\n"
    "Este Faturamento também está ligado a este projeto no Redmine, mas uma "
    "tarefa do GLPI pertence a um só projeto. Ele foi migrado no projeto "
    "GLPI {owner_project} (RDM {owner_root}), tarefa GLPI {task_id}, com as "
    "notas e os arquivos dele."
)
APPLY_SHARED_FATURAMENTO_NOTE_WRITTEN = (
    "[OK] Faturamento RDM {fat_id} pertence ao projeto GLPI {owner_project} "
    "(RDM {owner_root}); nota de referência gravada: Nota {note_id} → Project {project_id}."
)
APPLY_SHARED_FATURAMENTO_NOTE_EXISTS = (
    "[--] Faturamento RDM {fat_id} pertence ao projeto GLPI {owner_project} "
    "(RDM {owner_root}); a nota de referência já existe (Nota {note_id})."
)
APPLY_SHARED_FATURAMENTO_NOTE_FAILED = (
    "[AVISO] Faturamento RDM {fat_id} pertence ao projeto GLPI {owner_project} "
    "(RDM {owner_root}); a nota de referência NÃO foi gravada: {detail}"
)
APPLY_PROJECT_RECOVERED = (
    "[OK] A gravação do projeto caiu sem resposta, mas o GLPI o criou: GLPI "
    "{glpi_id} (RDM {issue_id}) tem o marcador desta raiz - a migração continua nele."
)
APPLY_FATURAMENTO_DEGRADED = (
    "[AVISO] A tarefa de Faturamento RDM {issue_id} foi criada (GLPI "
    f"{{task_id}}), mas o GLPI recusou a linha do container {_C_FATURAMENTO}. Os valores estão "
    "no relatório e podem ser preenchidos à mão na aba Faturamento.\n"
    "  Detalhe: {detail}"
)
APPLY_ATTACHMENTS_HEADER = "-- Anexos: {count} arquivo(s) a enviar --"
APPLY_ATTACHMENT_UPLOADED = (
    "[OK] Anexo {attachment_id} de RDM {issue_id} enviado: Documento {glpi_id} "
    "→ {itemtype} {items_id} ({filename})."
)
APPLY_ATTACHMENT_DEDUP = (
    "[--] Anexo {attachment_id} de RDM {issue_id} já existe no GLPI "
    "(Documento {glpi_id}); nada foi enviado."
)
# Degradation, never an abort - the same rule as the container-26 row: the item
# is already written and a half-migrated project is worse than a missing file.
APPLY_ATTACHMENT_FAILED = (
    "[AVISO] Anexo {attachment_id} de RDM {issue_id} ({filename}) não foi "
    "migrado: {detail}\n"
    "  O item no GLPI foi mantido; o arquivo continua no Redmine."
)
APPLY_ATTACHMENT_NO_HOST = (
    "[AVISO] Anexo {attachment_id} de RDM {issue_id} ({filename}) não tem item "
    "de destino no GLPI; não foi migrado."
)

APPLY_NOTES_HEADER = "-- Notas: {count} nota(s) a gravar --"
APPLY_NOTE_WRITTEN = (
    "[OK] Nota {journal_id} de RDM {issue_id} gravada: Nota {glpi_id} "
    "→ {itemtype} {items_id}."
)
APPLY_NOTE_DEDUP = (
    "[--] Nota {journal_id} de RDM {issue_id} já existe no GLPI "
    "(Nota {glpi_id}); nada foi gravado."
)
# Degradation, never an abort - the same rule the attachments follow: the
# project, its tasks and its files are already written by the time this runs.
APPLY_NOTE_FAILED = (
    "[AVISO] Nota {journal_id} de RDM {issue_id} não foi migrada: {detail}\n"
    "  O item no GLPI foi mantido; a nota continua no Redmine."
)
APPLY_NOTE_NO_HOST = (
    "[AVISO] Nota {journal_id} de RDM {issue_id} não tem item de destino no "
    "GLPI; não foi migrada."
)

APPLY_STEP_FAILED = "[FALHA] {step}: {detail}"
APPLY_DONE = "== Migração concluída. =="

REPORT_SAVED = "Relatório salvo em: {path}"
REPORT_NOTHING_WRITTEN = (
    "Nada foi gravado no GLPI. Use --apply para executar a migração."
)

# ---------------------------------------------------------------------------
# Reset de uma migração (reset_migration.py)
# ---------------------------------------------------------------------------
RESET_DESCRIPTION = (
    "Esquece uma migração já feita para que a mesma issue possa ser migrada de "
    "novo: apaga o marcador rdmfield órfão no GLPI e as linhas do mapa local. "
    "Por padrão apenas diagnostica, sem apagar nada."
)

CLI_HELP_RESET_ISSUE = "Número da issue raiz no Redmine cuja migração será esquecida."
CLI_HELP_RESET_APPLY = (
    "Apaga de verdade. Sem esta opção o comando só mostra o que seria apagado."
)
CLI_HELP_RESET_YES = (
    "Confirma sem perguntar. Só tem efeito junto com --apply."
)
CLI_HELP_RESET_LOCAL_ONLY = (
    "Limpa somente o mapa local (SQLite). O GLPI não é consultado nem alterado; "
    "o marcador rdmfield continua bloqueando a migração."
)

RESET_HEADER = "== Reset da migração — RDM {issue_id} =="
RESET_MODE_DRY = (
    "MODO DIAGNÓSTICO: nada será apagado. Use --apply para apagar de verdade."
)
RESET_MODE_APPLY = "MODO APAGAR (--apply): o marcador e o mapa local serão apagados."
RESET_MODE_LOCAL_ONLY = "Somente mapa local (--local-only): o GLPI não será tocado."

RESET_TREE_SCANNED = (
    "Árvore lida no Redmine: {count} issue(s) — raiz, tarefas, Faturamentos e "
    "itens fora de escopo."
)
RESET_TREE_FAILED = (
    "Não foi possível ler a árvore da issue {issue_id} no Redmine. Nada foi "
    "alterado.\n  Detalhe: {detail}"
)

RESET_LOCAL_HEADER = "-- Mapa local ({path}) --"
RESET_LOCAL_ROW = "  RDM {issue_id:<7} {itemtype:<38} GLPI {glpi_id:<7} {migrated_at}"
RESET_LOCAL_EMPTY = "  (nenhuma linha para esta árvore)"
RESET_LOCAL_COUNT = "  Total: {count} linha(s) a apagar."

# No container number in the header: since 2026-11-12 a marker may sit in the
# current container or in the retired 17, and each line names its own.
RESET_MARKER_HEADER = "-- Marcador RDM no GLPI --"
RESET_MARKER_NONE = (
    "  (nenhum marcador para esta issue — o GLPI já não bloqueia a migração)"
)
RESET_MARKER_ORPHAN = (
    "  [ÓRFÃO] linha {row_id} de {itemtype} aponta para o projeto {project_id}, que não existe "
    "mais. Pode ser apagada."
)
RESET_MARKER_TRASHED = (
    "  [NA LIXEIRA] linha {row_id} de {itemtype} aponta para o projeto {project_id}, que está "
    "na lixeira do GLPI. Será apagada — se o projeto for restaurado depois, "
    "ficará sem marcador e poderá ser duplicado."
)
RESET_MARKER_ACTIVE = (
    "  [ATIVO] linha {row_id} de {itemtype} aponta para o projeto {project_id}, que continua "
    "existindo no GLPI."
)
RESET_REFUSED_ACTIVE = (
    "O projeto ainda existe no GLPI, então o marcador não é órfão e nada foi "
    "apagado.\n"
    "Apague primeiro o projeto no GLPI (ou use --local-only para limpar apenas "
    "o mapa local) e execute este comando de novo."
)

RESET_CONFIRM_PROMPT = (
    "Confirma apagar o marcador no GLPI e as linhas do mapa local? "
    "Digite 'sim' para continuar: "
)
RESET_CANCELLED = "Reset cancelado. Nada foi apagado."
RESET_NOTHING_TO_DO = (
    "Nada a apagar: não há marcador no GLPI nem linhas no mapa local para esta "
    "issue."
)

RESET_MARKER_DELETED = "[OK] Marcador apagado: {itemtype} linha {row_id}."
RESET_MARKER_DELETE_FAILED = (
    "[FALHA] O GLPI recusou apagar a linha {row_id}: {detail}\n"
    "  O mapa local NÃO foi alterado."
)
RESET_LOCAL_DELETED = "[OK] Mapa local: {count} linha(s) apagada(s)."
RESET_LOCAL_DELETE_FAILED = (
    "[FALHA] O marcador no GLPI já foi apagado, mas o mapa local não: {detail}\n"
    "  Execute de novo com --local-only para terminar a limpeza."
)

RESET_VERIFY_OK = (
    "== Reset concluído. A issue {issue_id} pode ser migrada de novo. =="
)
RESET_VERIFY_FAILED = (
    "[FALHA] Depois de apagar, o marcador rdmfield da issue {issue_id} ainda é "
    "encontrado no GLPI. A migração continuará bloqueada."
)

# ---------------------------------------------------------------------------
# Painel web (web/)
# ---------------------------------------------------------------------------
# The panel is a second front end over the same migration code. Its strings live
# here for the same reason as every other string: one place to audit that no
# English or Polish leaks into what the user reads.

UI_APP_TITLE = "Migração Redmine → GLPI"
UI_APP_SUBTITLE = "Painel de operação"

UI_NAV_MIGRATION = "Migração"
UI_NAV_AUDIT = "Auditoria"
UI_NAV_HISTORY = "Histórico"
UI_NAV_CONFIG = "Configuração"

UI_STATUS_CHECKING = "verificando…"
UI_STATUS_ONLINE = "conectado"
UI_STATUS_OFFLINE = "sem conexão"

UI_MODE_DRY_RUN = "Simulação"
UI_MODE_APPLY = "Gravação"
UI_MODE_APPLY_BANNER = (
    "MODO GRAVAÇÃO — os dados serão escritos no GLPI após a sua confirmação."
)

UI_ISSUE_LABEL = "Número da issue no Redmine"
UI_ISSUE_PLACEHOLDER = "ex.: 20238"
UI_RUN_DRY_RUN = "Simular"
UI_RUN_APPLY = "Analisar e gravar"
UI_RUNNING = "Executando…"

UI_CONFIRM_TITLE = "Confirmar gravação no GLPI"
UI_CONFIRM_BODY = (
    "O relatório acima descreve exatamente o que será criado. Esta ação grava "
    "no GLPI e esta versão não desfaz nem atualiza projetos já migrados."
)
UI_CONFIRM_HINT = "Digite 'sim' para confirmar:"
# Same words the CLI accepts, exposed to the browser so the confirm button only
# lights up on a valid answer. The server still validates independently - like
# the CLI, anything else counts as "cancel", so a typo must not reach it.
UI_CONFIRM_ACCEPT_WORDS = sorted(APPLY_CONFIRM_ACCEPT)
UI_CONFIRM_OK = "Gravar no GLPI"
UI_CONFIRM_CANCEL = "Cancelar"
UI_CONFIRM_REJECTED = "Confirmação inválida. Nada foi gravado no GLPI."
UI_CONFIRM_EXPIRED = (
    "Tempo de confirmação esgotado; a sessão do GLPI foi encerrada. "
    "Nada foi gravado. Execute a análise novamente."
)

UI_JOB_BUSY = "Já existe uma execução em andamento. Aguarde a conclusão."

# -- purge_import.py (fase 0 da migração em lote) --------------------------

CLI_HELP_PURGE = (
    "Remove o import em lote de 2026-06-06 e os projetos de teste do GLPI. "
    "Sem --apply apenas mostra o que seria removido."
)
CLI_HELP_PURGE_APPLY = "Executa a remoção. Exige confirmação."
CLI_HELP_PURGE_YES = "Confirma sem perguntar (para pipelines)."
CLI_HELP_PURGE_REPORT = "Caminho do arquivo de registro da limpeza."

# The tool is retired (2026-09-10). Everything below it still exists because the
# planning functions are the record of what was measured on the TEST instance;
# nothing can reach the network through them any more. See PURGE_DISABLED.
PURGE_DISABLED = (
    "purge_import.py foi DESATIVADO e não remove mais nada.\n"
    "  Motivo: ele foi calibrado na instância de TESTE, onde 1253 de 1274\n"
    "  projetos vinham de um import que havia gravado o marcador rdmfield\n"
    "  trocado. Esta instância não é aquela. Medido em 2026-09-10:\n"
    "    - 1004 projetos seriam removidos, e NENHUM tem marcador rdmfield,\n"
    "      ou seja, não há dedup envenenado para consertar aqui;\n"
    "    - 236 deles nem sequer se chamam \"RDM <n>\" — são projetos normais\n"
    "      do cliente, anteriores a esta ferramenta;\n"
    "    - a lista de preservados aponta ids 1286-1298, que não existem nesta\n"
    "      instância, então ela não protegia nada.\n"
    "  A migração não precisa desta fase: use migrate_batch.py diretamente."
)

# Two headers, not one: the saved report is evidence of a destructive
# operation, so it must say on its face whether it describes an intention
# (dry-run) or an action that already happened (--apply). render_purge_report
# selects between them on its `applied` flag - see CLAUDE.md's controller
# ruling for 2026-08-27's Task 4.
PURGE_HEADER_PLANNED = "LIMPEZA DO IMPORT DE 2026-06-06 — PLANEJADA (nada foi removido)"
PURGE_HEADER_APPLIED = "LIMPEZA DO IMPORT DE 2026-06-06 — EXECUTADA"
PURGE_TARGET_COUNT = "Projetos selecionados para remoção: {count}"
PURGE_KEPT_COUNT = "Projetos preservados: {count}"
PURGE_TARGET_LINE = "  {project_id:>6} | ent {entity:>3} | marcador {marker:<12} | {name}"
PURGE_KEEP_VIOLATION = (
    "ABORTADO: {detail}. Nenhum projeto foi removido. "
    "Corrija a regra de seleção antes de tentar de novo."
)
PURGE_CONFIRM_PROMPT = (
    "Isto remove {count} projetos do GLPI de forma DEFINITIVA (force_purge). "
    "Digite 'sim' para continuar: "
)
PURGE_CANCELLED = "Limpeza cancelada. Nada foi removido."
PURGE_NOTHING_TO_DO = "Nada a remover: o alvo está vazio."
PURGE_ROW_DELETED = "  removido {itemtype} {row_id} (projeto {project_id})"
PURGE_PROJECT_DELETED = "  removido Project {project_id}"
PURGE_ITEM_FAILED = (
    "  FALHA em {itemtype} {row_id} do projeto {project_id}: {detail}"
)
PURGE_SUMMARY = (
    "Removidos {projects} projetos, {tasks} tarefas, {containers} linhas de "
    "container, {notes} notas, {links} vínculos de documento. "
    "Falhas: {failed}."
)
PURGE_VERIFY_OK = (
    f"Verificação: restam {{projects}} projetos e {{containers}} linhas de container {_C_PROJECT}, "
    "todas pertencentes aos projetos preservados ({stray} órfãs)."
)
PURGE_VERIFY_FAILED = (
    "Verificação FALHOU: restam {projects} projetos e {containers} linhas de "
    f"container {_C_PROJECT}, das quais {{stray}} não pertencem a nenhum projeto vivo. "
    "Esperado {expected_projects} projetos e somente linhas preservadas."
)
PURGE_REPORT_SAVED = "Registro da limpeza salvo em {path}"
UI_JOB_NOT_FOUND = "Execução não encontrada ou já expirada."
UI_ISSUE_INVALID = "Informe um número de issue válido."
UI_TRACKER_INVALID = "Informe um número de tracker válido."

UI_CARD_PROJECT = "Projeto"
UI_CARD_TASKS = "Tarefas"
UI_CARD_FATURAMENTO = "Faturamento"
UI_CARD_WRITTEN = "Campos gravados"
UI_CARD_IGNORED = "Campos ignorados"
UI_CARD_UNRESOLVED = "Não resolvidos"

UI_WARN_UNRESOLVED = "{count} referência(s) não resolvida(s)"
# UI_WARN_MANDATORY was here until 2026-08-19: "{count} campo(s) obrigatório(s)
# sem dados — bloqueia a gravação", shown as a critical badge. GLPI does not
# block: every field of the project container reads mandatory = 0. Deleted rather than
# reworded because the count is already in the summary payload and section 5 of
# the report names the columns properly. See the comment in web/static/app.js.
# "warning": the container-26 row is written anyway, just incomplete.
UI_WARN_MANDATORY_FATURAMENTO = (
    "{count} campo(s) obrigatório(s) do Faturamento sem dados"
)
UI_WARN_SKIPPED = "{count} subtarefa(s) ignorada(s)"
UI_WARN_FAILURES = "{count} filho(s) ilegível(is) no Redmine"
UI_WARN_CYCLES = "{count} ciclo(s) na árvore"
UI_WARN_DEGRADED = "{count} linha(s) de Faturamento não gravada(s)"
UI_WARN_INTEGRITY = "Conferência de integridade FALHOU — não grave"

UI_REPORT_HEADING = "Relatório completo"
UI_REPORT_COPY = "Copiar"
UI_REPORT_COPIED = "Copiado"
UI_REPORT_DOWNLOAD = "Baixar .txt"
UI_CONSOLE_HEADING = "Execução"

UI_AUDIT_TRACKER_LABEL = "Tracker do Redmine"
UI_AUDIT_RUN = "Auditar dicionários"
UI_AUDIT_INTRO = (
    "Lista os valores que existem no Redmine e seriam perdidos porque não há "
    "entrada correspondente no dicionário do GLPI. Não grava nada."
)
UI_AUDIT_COL_FIELD = "Campo"
UI_AUDIT_COL_VALUE = "Valor sem correspondência"
UI_AUDIT_COL_COUNT = "Issues afetadas"
UI_AUDIT_COMPLETE = "Cobertura completa — nenhum valor seria perdido."

UI_HISTORY_INTRO = (
    "O que já foi criado no GLPI, segundo o mapa local (migration.db)."
)
UI_HISTORY_COL_REDMINE = "RDM"
UI_HISTORY_COL_GLPI = "GLPI"
UI_HISTORY_COL_ITEMTYPE = "Tipo"
UI_HISTORY_COL_PARENT = "Pai (RDM)"
UI_HISTORY_COL_STATUS = "Situação"
UI_HISTORY_COL_DATE = "Data"
UI_HISTORY_FILTER = "Filtrar…"
UI_HISTORY_EMPTY = "Nenhuma migração registrada ainda."

UI_CONFIG_INTRO = (
    "Somente leitura. Para alterar, edite os arquivos em config/ e reinicie o "
    "painel."
)
UI_CONFIG_ENV = "Credenciais (.env)"
UI_CONFIG_ENV_INTRO = (
    "Apenas a presença de cada variável é exibida; os valores nunca saem do "
    "servidor."
)
UI_CONFIG_ENV_PRESENT = "definida"
UI_CONFIG_ENV_MISSING = "ausente"
UI_CONFIG_SCOPE = "Escopo da migração"
UI_CONFIG_MAPPING = "Mapeamento de campos (mapping.yml)"
UI_CONFIG_STATUS_MAP = "Mapa de status (status_map.yml)"
UI_CONFIG_USER_MAP = "Mapa de usuários (user_map.yml)"
UI_CONFIG_NEVER_WRITE = "Colunas nunca gravadas"

# The instance the panel is pointed at. Hosts only - Settings.secret_values()
# covers the three tokens and nothing else, and after the move from TEST to
# PRODUCTION on 2026-09-03 "which GLPI is this?" is the first question the tab
# has to answer.
UI_CONFIG_INSTANCE = "Instância conectada"
UI_CONFIG_INSTANCE_INTRO = (
    "Endereços em uso nesta execução. Os tokens nunca são exibidos."
)
UI_CONFIG_INSTANCE_GLPI = "GLPI"
UI_CONFIG_INSTANCE_REDMINE = "Redmine"
UI_CONFIG_ENTITY_MAP = "Mapa de entidades (entity_map.yml)"
UI_CONFIG_ENTITY_MAP_INTRO = (
    "O Cliente da issue define a entidade do projeto no GLPI. A chave é o "
    "completename, resolvido no preflight; o 'ID teste' serve apenas de "
    "conferência. Um Cliente fora deste mapa não é erro: o projeto vai para a "
    "entidade padrão e o relatório diz por quê."
)
UI_CONFIG_ENTITY_MAP_ID_TESTE = "ID teste"
UI_CONFIG_CONSTANTS = "Parâmetros operacionais"
UI_CONFIG_BATCH_PROJECTS = "Projetos do Redmine (migração em lote)"
UI_CONFIG_RELOAD = "Recarregar"
UI_CONFIG_ERROR = "Não foi possível ler a configuração: {detail}"

UI_NAV_STATUS = "Progresso"
UI_STATUS_INTRO = (
    "Quanto da migração já está no GLPI, projeto a projeto, com o id que cada "
    "raiz do Redmine recebeu. A página abre a partir da última leitura salva; "
    "atualizar relê o GLPI e o Redmine e pode levar horas."
)
UI_STATUS_EMPTY = (
    "Nenhuma leitura salva ainda. Use “Atualizar” para ler o GLPI e o Redmine "
    "e montar o painel pela primeira vez."
)
UI_STATUS_REFRESH = "Atualizar"
UI_STATUS_VERIFY_LABEL = "Conferir cada árvore contra o Redmine"
UI_STATUS_VERIFY_HINT = (
    "Compara tarefas, notas e arquivos com a origem. Um GET por projeto migrado."
)
UI_STATUS_STAMP = "Leitura de {saved_at}"
UI_STATUS_STAMP_NEVER = "Sem leitura salva"
UI_STATUS_READONLY = "Somente leitura: esta aba nunca grava no GLPI nem no Redmine."
UI_STATUS_MEASURING = "Medindo o escopo no Redmine (uma varredura por projeto)..."
UI_REPORTS_DIR_UNWRITABLE = (
    "Não é possível gravar no diretório de relatórios: {path}\n"
    "Detalhe: {detail}\n"
    "Aponte MIGRATION_REPORTS_DIR para um diretório com permissão de escrita "
    "(por exemplo /var/lib/redmine-glpi/reports) e reinicie o serviço. "
    "Nada foi lido nem gravado."
)
UI_STATUS_OPEN_TAB = "Abrir em nova aba"

UI_NAV_BATCH = "Lote"
UI_BATCH_INTRO = (
    "Migra todas as raízes pendentes de um projeto do Redmine, uma a uma, pelo "
    "mesmo caminho da migração individual — anexos e notas incluídos. Uma "
    "falha é registrada e a execução continua."
)
UI_BATCH_PROJECT_LABEL = "Projeto do Redmine"
UI_BATCH_PROJECT_INVALID = "Selecione um projeto do Redmine válido."
UI_BATCH_LIMIT_LABEL = "Máximo de itens (opcional)"
UI_BATCH_LIMIT_PLACEHOLDER = "todos"
# 500 é decisão operacional, não limite técnico: uma partida supervisionável,
# que cabe numa sessão de trabalho e deixa um relatório que dá para ler. O
# servidor continua aceitando qualquer número - quem escolhe é o operador.
UI_BATCH_LIMIT_DEFAULT = 500
UI_BATCH_LIMIT_HINT = (
    "Recomendado: 500 projetos por execução. Deixe vazio para processar toda a fila."
)
UI_BATCH_LIMIT_INVALID = "O máximo de itens deve ser um número maior que zero."
UI_BATCH_RUN = "Simular lote"
UI_BATCH_RUN_APPLY = "Analisar e gravar lote"
UI_BATCH_RUNS_HEADING = "Execuções anteriores"
UI_BATCH_RUNS_INTRO = (
    "Retomar reprocessa o que ficou pendente ou falhou. Itens já concluídos "
    "não são refeitos."
)
UI_BATCH_OPEN = "Ver relatório"
UI_BATCH_RESUME = "Retomar"
UI_BATCH_RESUME_APPLY = "Retomar e gravar"
UI_BATCH_NO_RUNS = "Nenhuma execução em lote registrada ainda."
UI_BATCH_RUN_NOT_FOUND = (
    "Execução '{run_id}' não existe no livro-razão. Uma fila vazia não é o "
    "mesmo que uma execução concluída."
)
UI_BATCH_COL_RUN = "Execução"
UI_BATCH_COL_PROJECT = "Projeto"
UI_BATCH_COL_STARTED = "Início"
UI_BATCH_COL_TOTAL = "Fila"
UI_BATCH_COL_RESUMABLE = "A retomar"
UI_BATCH_COL_ISSUE = "RDM"
UI_BATCH_COL_STATE = "Situação"
UI_BATCH_COL_DETAIL = "Motivo"
UI_BATCH_COL_REPORT = "Relatório"
UI_BATCH_PROGRESS = "{done} de {total}"
UI_BATCH_QUEUE_FOUND = "Fila: {count} raiz(es) pendente(s). Execução {run_id}."
UI_BATCH_QUEUE_EMPTY = "Nada pendente: todas as raízes já estão no GLPI."
UI_BATCH_CONFIRM_BODY = (
    "Isto vai criar até {count} projetos no GLPI, um por raiz da fila. Esta "
    "versão não desfaz nem atualiza projetos já migrados."
)
UI_BATCH_NO_CONSOLE = (
    "Esta execução não tem registro de console — ela é anterior a esse "
    "recurso. Os relatórios por item e o resumo continuam disponíveis."
)
UI_BATCH_CONSOLE_DOWNLOAD = "Baixar console.txt"
UI_BATCH_SUMMARY_HEADING = "Resumo da execução"
# Shown when an older run is reopened from the list, so a finished run is never
# confused with one that is still going.
UI_BATCH_VIEWING = "Execução {run_id} — {label} (concluída)"
UI_BATCH_SUMMARY_DOWNLOAD = "Baixar resumo.txt"
UI_BATCH_ITEM_REPORT = "abrir"
UI_BATCH_STATE_OK = "migrado"
UI_BATCH_STATE_FAILED = "falhou"
UI_BATCH_STATE_SKIPPED = "já existia"
UI_BATCH_STATE_PENDING = "pendente"
# The console is capped for a batch; the report files on disk are not. Said out
# loud so a truncated console is never read as a truncated migration.
UI_BATCH_LOG_TRUNCATED = (
    "O console mostra apenas as linhas mais recentes. O registro completo de "
    "cada item está em reports/<execução>/."
)

UI_EMPTY = "(nenhum)"
UI_UNEXPECTED_ERROR = "Erro inesperado: {detail}"

# -- migrate_batch.py (fase 1) ---------------------------------------------

BATCH_ITEM_START = "[{position}/{total}] RDM {issue_id}"
BATCH_ITEM_ALREADY = "já migrado no GLPI (projeto {glpi_id})"
BATCH_ITEM_FAILED = "  FALHA em RDM {issue_id}: {detail}"

# -- batch/report.py (phase 1 summary) ----------------------------------------

BATCH_SUMMARY_HEADER = "RESUMO DA MIGRAÇÃO EM LOTE — {label} (execução {run_id})"
BATCH_SUMMARY_TOTAL = "Itens na fila: {total}"
BATCH_SUMMARY_STATE = "  {state:<8}: {count}"
BATCH_SUMMARY_FAILURES = "FALHAS ({count}) — cada uma com o motivo:"
BATCH_SUMMARY_FAILURE_LINE = "  RDM {issue_id}: {detail}"
BATCH_SUMMARY_NO_FAILURES = "Nenhuma falha."
BATCH_SUMMARY_PURGE_HEADER = "REGISTRO DA LIMPEZA (FASE 0)"
BATCH_SUMMARY_SAVED = "Resumo salvo em {path}"

# -- migrate_batch.py CLI (phase 1) ----------------------------------------

CLI_HELP_BATCH = (
    "Migra em lote todos os projetos pendentes de um projeto do Redmine. "
    "Sem --apply apenas planeja."
)
CLI_HELP_BATCH_PROJECT = "Identificador do projeto no Redmine."
CLI_HELP_BATCH_LIMIT = "Migra no máximo N raízes nesta execução."
CLI_HELP_BATCH_ISSUES = (
    "Migra somente estas raízes (RDM separados por vírgula), na ordem do Redmine. "
    "Cada uma precisa ser raiz do projeto informado em --project e ainda não migrada."
)
BATCH_ISSUES_NOT_ROOTS = (
    "[FALHA] Estes RDM não são raízes pendentes do projeto {project}: {ids}.\n"
    "Confira o projeto (--project) e se a issue é raiz (sem pai) do tracker certo. "
    "Nada foi migrado."
)
BATCH_ISSUES_ALREADY = "[--] Já migrados, fora da fila: {ids}."
CLI_HELP_BATCH_RESUME = "Retoma a execução informada, refazendo pendentes e falhas."
CLI_HELP_BATCH_REPORTS = "Diretório dos relatórios (padrão: reports)."
CLI_HELP_BATCH_PURGE_RECORD = "Registro da fase 0, incorporado ao resumo final."
BATCH_QUEUE = "Fila: {count} raízes. Execução {run_id}."
BATCH_NOTHING_TO_DO = "Nada pendente: todas as raízes já estão no GLPI."
BATCH_CONFIRM_PROMPT = (
    "Isto vai criar até {count} projetos no GLPI. Digite 'sim' para continuar: "
)

# -- fix wave 2026-08-27: batch abort, report failures, orphan container rows -

# batch/runner.py - a dead GLPI session must end the run, not manufacture
# thousands of identical "failures" that the ledger cannot tell from real ones.
BATCH_ABORTED_CONSECUTIVE = (
    "ABORTADO: {count} falhas consecutivas. A sessão do GLPI provavelmente "
    "caiu — as tentativas seguintes seriam inúteis. Os itens restantes "
    "continuam pendentes; retome com --resume {run_id}."
)
BATCH_REPORT_WRITE_FAILED = (
    "  AVISO: RDM {issue_id} foi migrado, mas o relatório não pôde ser "
    "gravado em {path}: {detail}"
)

# batch/runner.py - the panel's progress feed failed. The item itself is fine;
# it was already written to GLPI before the callback ran.
BATCH_PROGRESS_CALLBACK_FAILED = (
    "  AVISO: RDM {issue_id} foi migrado, mas o painel não pôde ser "
    "notificado: {detail}"
)

# web/jobs.py - the transcript could not be written. Bookkeeping, not the work:
# the migration itself is unaffected, and this line still reaches the console.
BATCH_CONSOLE_WRITE_FAILED = (
    "AVISO: o registro da execucao nao pode ser gravado em {path}: {detail}. "
    "A migracao continua; apenas o console deixa de ser salvo em disco."
)

# web/jobs.py - the run finished and is already in the ledger; only the copy
# on disk failed. Said out loud so the operator knows where the record is not.
BATCH_SUMMARY_WRITE_FAILED = (
    "AVISO: a execução terminou, mas o resumo não pôde ser gravado em "
    "{path}: {detail}. O resumo continua disponível no painel."
)

# migrate_batch.py
BATCH_PURGE_RECORD_UNREADABLE = (
    "AVISO: o registro da fase 0 em {path} não pôde ser lido ({detail}). "
    "O resumo segue sem ele."
)
BATCH_RUN_NOT_FOUND = (
    "Execução '{run_id}' não existe no livro-razão ({db}). Verifique o "
    "identificador; uma fila vazia não é o mesmo que uma execução concluída."
)

# purge_import.py - container-15 rows whose host project is already gone are
# exactly the poison this phase removes, and were previously never selected.
PURGE_ORPHAN_HEADER = (
    f"Linhas de container {_C_PROJECT} órfãs (o projeto hospedeiro já não existe): {{count}}"
)
PURGE_ORPHAN_LINE = (
    "  linhas {rows} | ex-projeto {project_id} | marcador {marker}"
)
