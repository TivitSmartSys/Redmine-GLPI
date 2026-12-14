"""Configuration loading and migration-wide constants.

Secrets come exclusively from environment variables / .env (spec section 2).
Nothing here may ever be printed - see report.messages.redact().
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv

CONFIG_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = CONFIG_DIR.parent

# ---------------------------------------------------------------------------
# GLPI plugin containers (verified via API, spec sections 6.1 and 6.5)
# ---------------------------------------------------------------------------

# Container 23 - "adicionalprojetosenel" ("Projetos Enel"), type "tab", one row
# per Project.
#
# CHANGED 2026-11-12 (measured live on production the same day). The admin
# created this NEW container and deactivated container 17
# "camposadicionaisprojeto" (type "dom"), which every project migrated until
# then was written to. Container 23 has the same 22 fields; because a field
# name must be unique across the plugin, every non-dropdown field got the
# `two` suffix (`rdmfieldtwo`, `valordoprojetofieldtwo`, ...). Dropdown fields
# kept their names and therefore share container 17's dictionaries. All 22
# read is_active 1, mandatory 0.
#
# Being "tab" rather than "dom" matters in one place: the plugin validates a
# "dom" container inside POST /Project, a "tab" one never - so a mandatory flag
# here cannot refuse the project the way it could on container 17. The row is
# written by write_additional_fields_row either way (create-or-update).
#
# History: TEST numbered the project container 15, production 17 until this
# date; production's own 15 is "adicionaltarefamp" and 16 "adicionalsolucao".
CONTAINER_ID_ADDITIONAL_FIELDS = 23
ITEMTYPE_ADDITIONAL_FIELDS = "PluginFieldsProjectadicionalprojetosenel"

# The dedup marker column on the project container (spec 9.1). Must match the
# `column:` fed by `issue_id` in mapping.yml's container15 section - pinned by
# tests/test_marker_column.py.
MARKER_COLUMN = "rdmfieldtwo"

# Container 17, inactive since 2026-11-12 but still holding the markers of
# every project migrated before then - 11 rows measured that day (GLPI 484,
# 945, 1032-1038, 1041, 1043). It is READ by every marker lookup and never
# written again. Dropping it from the lookups would make dedup blind to those
# 11 projects and the next batch would migrate each of them a second time.
LEGACY_ITEMTYPE_ADDITIONAL_FIELDS = "PluginFieldsProjectcamposadicionaisprojeto"
LEGACY_MARKER_COLUMN = "rdmfield"

# Every (container itemtype, marker column) a marker may live in, current first.
MARKER_SOURCES: tuple[tuple[str, str], ...] = (
    (ITEMTYPE_ADDITIONAL_FIELDS, MARKER_COLUMN),
    (LEGACY_ITEMTYPE_ADDITIONAL_FIELDS, LEGACY_MARKER_COLUMN),
)

# Container 26 - "faturamento", type "tab", attached to ProjectTask.
#
# CHANGED 2026-08-06. Until now Faturamento was a container-25 row on the
# Project ("container 26 is the twin for another itemtype and must NOT be used
# here"). GLPI was reconfigured: a tracker-15 issue is now a ProjectTask of type
# Faturamento carrying a container-26 row, and container 25 is abandoned - it is
# still is_active 1 on the instance, we simply never write to it again.
# Container 26 uses its own column spelling (the "...fieldtwo" suffix), so the
# two containers are NOT interchangeable; see the container26 section of
# mapping.yml.
# CHANGED 2026-09-03 for production: the container is id 18 "abadefaturamento",
# so the itemtype changes with the name. Both spellings of the trailing segment
# answer over REST (verified live the same day), the lower-case form is kept for
# consistency with the project container above. On TEST this was container 26,
# "faturamento". 16 fields, all is_active 1 and mandatory 0.
CONTAINER_ID_FATURAMENTO = 18
ITEMTYPE_FATURAMENTO = "PluginFieldsProjecttaskabadefaturamento"

# Container 16 - "camposadicionaistarefasdeprojeto", type "dom", on ProjectTask.
# Deliberately NOT written in this version (closed decision 2026-08-06): of its
# five fields three are is_active 0, and the dictionary behind the one real
# counterpart (tipodesitefield <- "Tipo de Site") is empty, so every value would
# be skipped anyway. Recorded here because it is a "dom" container: the moment
# any of its fields is flagged mandatory, POST /ProjectTask starts failing the
# same way POST /Project did, and the fix is the one in main.project_create_payload.
# PRODUCTION, re-measured 2026-11-12: the counterpart is id 15
# "adicionaltarefamp", the only "dom" container on ProjectTask, carrying the
# same `prioridadefield` and `tipodesitefield` the test container had (plus a
# Location dropdown). All three read mandatory 0, so POST /ProjectTask is safe
# today. Production's own id 16 is "adicionalsolucao" on ITILSolution -
# unrelated - which is what this constant used to name. Only the Configuração
# tab reads it ("Container tarefas (nunca gravado)"); nothing writes to it.
CONTAINER_ID_TASK_ADDITIONAL_FIELDS = 15

# ---------------------------------------------------------------------------
# GLPI profile rights - the bit values are GLPI core constants (inc/define.php:
# READ 1, UPDATE 2, CREATE 4, DELETE 8, PURGE 16).
#
# Why we look at `projecttask` specifically. Diagnosed live on 2026-08-07 after
# POST /PluginFieldsProjecttaskfaturamento answered
#   ['ERROR_GLPI_ADD', 'Você não tem permissão para executar essa ação.']
# on RDM 18547 / task 14095. The Fields plugin checks the HOST itemtype's plain
# UPDATE bit before inserting a container row, so a "tab" container attached to
# a ProjectTask needs UPDATE on `projecttask`. The API profile (Super-Admin,
# id 4) had project=1151 but projecttask=1145 - the two missing bits being
# exactly UPDATE(2) and CREATE(4).
#
# Isolated by elimination, all four verified against the live instance:
#   - a minimal payload with no data column at all is refused  -> not the values
#   - the same payload plus entities_id=75 is refused           -> not the entity
#   - the same shape on container 25 (host Project) succeeds    -> not the code
#   - PUT /ProjectTask/<id> succeeds                            -> GLPI honours
#     "update my own tasks" there, while the plugin wants the plain UPDATE bit,
#     which is why the symptoms look contradictory
#
# The consequence is limited: only the container-26 row is refused, the task
# itself is created and apply degrades with a warning. Hence preflight WARNS
# rather than aborting - a project with no Faturamento is unaffected.
GLPI_RIGHT_UPDATE = 2
GLPI_RIGHTNAME_PROJECTTASK = "projecttask"

# ---------------------------------------------------------------------------
# Tracker scope (spec section 1a + overriding rules from PROMPT_dla_Claude_Code)
# ---------------------------------------------------------------------------

# Redmine tracker that becomes a ProjectTask of type Faturamento carrying a
# container-26 row, instead of a plain ProjectTask. This is the ONLY tracker
# that drives branching logic (spec section 3).
TRACKER_FATURAMENTO = 15

# Redmine tracker 18 "Atividades" - migrated as a ProjectTask of type Atividade.
TRACKER_ATIVIDADES = 18

# Redmine tracker 41 "Compras" - migrated as a ProjectTask of type Compras.
TRACKER_COMPRAS = 41

# Redmine trackers 39 "Projeto CEMIG" and 40 "Subtarefa Cemig", in scope since
# 2026-08-19. See the block above IN_SCOPE_TASK_TRACKERS for why they were out.
TRACKER_PROJETO_CEMIG = 39
TRACKER_SUBTAREFA_CEMIG = 40

# Trackers allowed to become a GLPI ProjectTask when found as a descendant.
# Everything else falls under the "child out of scope -> skip + report" rule
# (spec section 1a, decision variant c, closed in v1.5).
#
# 18 Atividades moved OUT of phase two on 2026-08-06: GLPI now has a
# ProjectTaskType "Atividade", so the 1259 issues become typed tasks.
#
# 41 Compras joined on 2026-08-06 for the same reason - a ProjectTaskType
# "Compras" (id 5) was created in GLPI. Measured live the same day: 72 issues,
# of which 56 hang directly off a tracker-14 (53) or tracker-42 (3) root and are
# therefore reachable by the tree walk. No Compras sits under an Atividade or
# under a skipped node, and none has children of its own, so the change adds no
# cascade. The remaining 16 have no parent at all: nothing reaches them and they
# are knowingly left unmigrated - Compras is a task tracker, never a root (its
# seven custom fields do not fit container 15 and the five mandatory columns
# would be empty, which GLPI would reject).
#
# 40 Subtarefa Cemig joined on 2026-08-19, with 39 as a root (below). CEMIG was
# out of scope since 2026-07-24 for one reason, recorded in spec 11.1: three of
# container 15's five mandatory columns have NO SOURCE on tracker 39 - `Valor do
# Projeto`, `Gestão` and `Responsável Cliente` do not exist on that tracker at
# all - so POST /Project would be refused with ERROR_GLPI_ADD "Alguns campos
# obrigatórios estão vazios". Re-measured live 2026-08-19 via GET
# /PluginFieldsField: all 25 fields of container 15 carry mandatory=0, which is
# the same finding as the 2026-08-07 sweep. The refusal no longer happens.
#
# THAT IS THE WHOLE DEPENDENCY. Should anyone re-flag one of those five columns,
# tracker 39 stops being migratable and the fix is GLPI-side - the migration
# cannot invent values it has no source for. MANDATORY_CONTAINER15_COLUMNS stays
# populated precisely so the dry-run keeps naming the three every time.
#
# Measured live 2026-08-19: tracker 40 has 49 issues, 35 of them hanging off the
# six tracker-39 roots. The other 14 are unreachable and knowingly left behind,
# exactly like the 16 orphan Compras - 8 have no parent, and 6 hang off issue
# 18575, which answers HTTP 403 to the API token. Their two custom fields
# (Pendência, Tipo de Pendência) have no column in glpi_projecttasks and reach
# the spec-9.4 comment dump, as Atividades and Compras do.
IN_SCOPE_TASK_TRACKERS = frozenset({14, 42, 18, 41, 40})

# Trackers accepted as a migration root. Atividades is a task-only tracker -
# it is never a root, only a descendant.
#
# 39 is the mirror image: a ROOT tracker only, deliberately absent from the task
# set above. Measured live 2026-08-19 - all six tracker-39 issues have no parent
# whatsoever, so it never appears as a child, and adding it to both sets would
# be a guess rather than a reading of the data. tests/test_scope_cemig.py pins
# the asymmetry, because "add CEMIG to scope" reads like it means both sets.
#
# Read by run_preflight since 2026-08-19 (root_tracker_rejection in main.py).
# Before that this set was consulted by nothing but the web UI, so `--issue`
# accepted any tracker at all and the tree walk made a Project out of it.
IN_SCOPE_ROOT_TRACKERS = frozenset({14, 42, 39})

# ---------------------------------------------------------------------------
# glpi_projecttasktypes - re-read live 2026-08-19, the full table being
#   1 Deslocamento, 2 Manutenção Preventiva, 3 Faturamento, 4 Atividade,
#   5 Compras, 6 Subtarefa Cemig
# Only trackers listed here get a type; 14 and 42 deliberately get none, so an
# untyped task reads as intentional rather than as a failed lookup.
#
# Row 6 was created by hand in GLPI on 2026-08-19 and its id read back rather
# than assumed - tracker 40 gets a type of its own instead of borrowing
# Atividade (4), so the 35 CEMIG subtasks stay distinguishable from the 1259
# issues of tracker 18.
# ---------------------------------------------------------------------------
PROJECTTASKTYPE_FATURAMENTO = 3
PROJECTTASKTYPE_ATIVIDADE = 4
PROJECTTASKTYPE_COMPRAS = 5
PROJECTTASKTYPE_SUBTAREFA_CEMIG = 6

TRACKER_TO_PROJECTTASKTYPE = {
    TRACKER_FATURAMENTO: PROJECTTASKTYPE_FATURAMENTO,
    TRACKER_ATIVIDADES: PROJECTTASKTYPE_ATIVIDADE,
    TRACKER_COMPRAS: PROJECTTASKTYPE_COMPRAS,
    TRACKER_SUBTAREFA_CEMIG: PROJECTTASKTYPE_SUBTAREFA_CEMIG,
}

# ---------------------------------------------------------------------------
# Container 15 fields flagged mandatory in GLPI (spec section 11.1).
# Missing data here may cause GLPI to reject the row - the dry-run report must
# highlight them before we attempt any write.
# ---------------------------------------------------------------------------
MANDATORY_CONTAINER15_COLUMNS = (
    # Container 23 spelling (since 2026-11-12): non-dropdown columns carry the
    # `two` suffix, dropdown columns kept their names. Container 23 is "tab",
    # so these flags can no longer refuse POST /Project - the tuple only drives
    # the report now.
    "valordoprojetofieldtwo",
    "responsvelclientefieldtwo",
    "plugin_fields_gestofielddropdowns_id",
    "plugin_fields_despesafielddropdowns_id",
    "plugin_fields_complexidadefielddropdowns_id",
)

# ---------------------------------------------------------------------------
# Container 26 fields flagged mandatory in GLPI - EMPTY since 2026-08-07.
#
# It used to hold five columns, one of them
# plugin_fields_statusfaturamentofielddropdowns_id, kept in the tuple ON PURPOSE
# so report section 5 would keep showing the open request to unflag field 225.
# That request has been granted: a sweep of GET /PluginFieldsField on 2026-08-07
# found mandatory=0 on EVERY field of container 26 - and of container 15 too.
# The tuple is emptied rather than deleted because both reporter.py and
# web/summary.py iterate it; an empty tuple simply stops producing the block.
#
# Container 26 flags never refused a write anyway (it is type "tab": the row is
# written straight to the container itemtype, a path that never reaches the
# plugin's validateValues() - verified in plugin source 1.24.3, where the
# generated row class extends PluginFieldsAbstractContainerInstance and neither
# overrides prepareInputForAdd nor calls validateValues). They only drove the
# report. Container 15 is the one where a mandatory flag REJECTS the project,
# which is why MANDATORY_CONTAINER15_COLUMNS above is left populated even though
# the live flags are currently 0 - it is a cheap guard against an admin
# re-flagging them, and the instance has flipped these before.
#
# NOTE for whoever repopulates this: a Fields-plugin column keeps the field's
# own name for every type EXCEPT dropdown, where the column is
# `plugin_fields_<name>dropdowns_id` - confirmed 2026-08-06 against the live
# container-25 row, which stores `plugin_fields_prioridadefielddropdowns_id`
# next to plain `ttulofield`.
MANDATORY_CONTAINER26_COLUMNS: tuple[str, ...] = ()

# ---------------------------------------------------------------------------
# entities_id - spec 11.3.
#
# HISTORY, because the rule reversed. Until 2026-08-12 the key was deliberately
# NOT sent: verified on the first real write (RDM 20238 -> Project 1265) that
# GLPI files the project in the API session's active entity, 75
# "TIVIT > SMART SYSTEMS", and the container-15 row inherits it. Every project
# migrated before that date (1265-1283) therefore sits in entity 75.
#
# CHANGED 2026-08-12: the project now goes to the entity of its `Cliente`, per
# config/entity_map.yml. The key is sent on EVERY project, including the
# fallback below - it is no longer safe to omit it, because preflight moves the
# session to the root entity (see set_active_entity_root) and an omitted key
# would file the project in entity 0 instead of 75.
#
# Verified live 2026-08-12 (GLPI 11.0.6) on a throwaway project purged the same
# minute: POST /Project with entities_id=4 lands in entity 4, and both the
# container-15 row and a ProjectTask under it inherit that entity.
# ---------------------------------------------------------------------------
OBSERVED_SESSION_ENTITY_ID = 75  # the session's own entity; informational

# Where a project goes when its Cliente has no entity in entity_map.yml - empty
# value, a name outside the map (COELCE, AMPLA, CGTF...), or one the sheet marks
# "Nao sera migrado". Same entity as before this feature existed, so an unmapped
# project behaves exactly as it always did.
DEFAULT_ENTITY_ID = 75

# GET /Entity needs an explicit range like every other list read: the tree has
# 98 rows on the test instance and GLPI answers with 15 without one, which would
# silently drop two thirds of the dictionary.
ENTITY_FETCH_RANGE = "0-999"

# Filename of the client -> entity map, loaded with load_yaml().
ENTITY_MAP_FILENAME = "entity_map.yml"

# ---------------------------------------------------------------------------
# Attachments -> GLPI Documents (spec section 3 left these out of v1; opened
# 2026-08-10).
#
# A Redmine attachment becomes a Document linked through Document_Item to the
# item its issue became. Verified on the live instance 2026-08-10, GLPI 11.0.6:
#   - CFG_GLPI['document_types'] lists both Project and ProjectTask, so both
#     hosts carry a "Documentos" tab;
#   - the API profile has document = 255 (every bit);
#   - glpi_documenttypes holds 76 rows, .xlsb/.msg/.eml/.ods among them, all
#     is_uploadable = 1 - which matters because RDM 16467 uses all four.
# ---------------------------------------------------------------------------
ITEMTYPE_DOCUMENT = "Document"
ITEMTYPE_DOCUMENT_ITEM = "Document_Item"

# ---------------------------------------------------------------------------
# Notes -> GLPI Notepad (the "Notas" tab)
#
# A Redmine journal entry that carries text becomes a Notepad row on the item
# its issue became. Verified on the live instance 2026-08-11, GLPI 11.0.6:
#   - GET /Project/1277/Notepad and GET /ProjectTask/14107/Notepad both answer
#     with a list, so both hosts carry the tab;
#   - GET /Notepad returns rows with itemtype Project and ProjectTask alike,
#     i.e. neither host is theoretical;
#   - GET /getActiveProfile has NO `notepad` key - a Notepad row rides on the
#     host item's right, and the profile already has project = 1151 and
#     projecttask = 1151. No new grant is needed, unlike container 26.
# ---------------------------------------------------------------------------
ITEMTYPE_NOTEPAD = "Notepad"

# ---------------------------------------------------------------------------
# Plugin "text" columns are VARCHAR(255)
#
# Diagnosed live 2026-08-11 on RDM 17444: POST /Project came back with
#   ERROR_GLPI_ADD "MySQL query error: Data too long for column
#   'andamentodoprojetofield' at row 1 (1406)"
# because "Andamento do Projeto" held 480 characters. Every Fields-plugin field
# of type `text` (verified via GET /PluginFieldsField: fields 160, 162, 186 and
# 189 of container 15) lands in a VARCHAR(255); the plugin's `textarea` type is
# the one backed by TEXT.
#
# The failure mode is what makes this dangerous rather than merely annoying:
# GLPI COMMITS THE PROJECT and only then does the plugin's add hook fail on its
# own INSERT. The project survives without a container row, so it carries no
# `rdmfield` marker, dedup cannot see it, and the next run creates a duplicate.
# That is the opposite of the mandatory-field case, where the plugin's
# validation refuses the project itself before anything is written.
#
# A sweep of trackers 14 and 42 on 2026-08-11 found 92 of 5589 issues over the
# limit, the worst at 2788 characters (RDM 2313).
#
# Closed decision 2026-08-11: truncate and report. This is a deliberate, narrow
# exception to "copy migrated data verbatim" - the alternative was dropping the
# field entirely on those 92 projects. Every truncation gets its own report line
# carrying the original length, so the loss is never silent.
PLUGIN_TEXT_MAX_LENGTH = 255

# Mapping sections whose columns live in a plugin container, i.e. the ones the
# limit above applies to. Core GLPI columns (Project.content, Project.comment,
# ProjectTask.comment) are TEXT and must NOT be truncated.
PLUGIN_CONTAINER_SECTIONS = frozenset({"container15", "container26"})

# ---------------------------------------------------------------------------
# Creation date: Redmine speaks UTC, this GLPI's clock does not
# ---------------------------------------------------------------------------
# Redmine's REST API answers `created_on` in UTC with a `Z` suffix
# ("2016-03-30T15:59:29Z" - measured on RDM 1240, 19074 and 20438). GLPI stores
# `date_creation` as a plain MySQL DATETIME with no timezone attached, in
# whatever the server clock says.
#
# Measured 2026-08-27: that clock runs at UTC-3. The probe that proved
# `date_creation` is honoured at all (throwaway project 1297) was stamped
# `date_mod` 2026-08-27 10:35:24 while UTC read 13:35. Copying the Redmine
# string verbatim would therefore file every project three hours ahead of the
# timestamps GLPI writes for itself, and a whole day late for anything created
# after 21:00 local time.
#
# A fixed offset, not a timezone database: `zoneinfo` has no tzdata on this
# machine, and adding the dependency would buy exactly one hour of accuracy on
# issues created during Brazilian DST (abolished in 2019, so 2016-2018 summers
# only) - on a column GLPI does not even show in its own forms. If GLPI ever
# moves to a server on a different clock, this is the single number to change.
REDMINE_TO_GLPI_UTC_OFFSET_HOURS = -3

# GLPI right name for documents, read from GET /getActiveProfile at preflight.
GLPI_RIGHTNAME_DOCUMENT = "document"
GLPI_RIGHT_CREATE = 4

# CFG_GLPI['document_max_size'] read live 2026-08-10: 50 (MB). Kept as a
# constant rather than read per run - a file over the limit is skipped and
# reported before anything is downloaded, and the value has to be known during
# the dry-run, which never opens a GLPI config call for it.
#
# THIS IS NOT THE EFFECTIVE CEILING. GLPI checks its own 50 MB and then hands
# the body to PHP, whose `post_max_size` is smaller and refuses it with
# ERROR_UPLOAD_FILE_TOO_BIG_POST_MAX_SIZE. Measured 2026-08-11 on RDM 17582:
# an 11.3 MB .docx uploaded, a 33.5 MB .eml did not, so the real limit is
# somewhere between. The API exposes the PHP value nowhere, which is why the
# dry-run cannot predict this and the upload is simply attempted.
#
# Do NOT lower this constant to a guessed PHP value: it exists to skip files
# GLPI ITSELF would reject, before the bytes are downloaded. Guessing lower
# would start skipping files that upload perfectly well. The fix belongs in
# php.ini (`post_max_size` and `upload_max_filesize`).
# RE-MEASURED 2026-09-03 on PRODUCTION: getGlpiConfig answers
# document_max_size = 10 (MB), not the 50 of the test instance - and NOT the 20
# the admin reported as raised. Whatever was changed, the API still reads 10, so
# any attachment over 10 MB is refused by GLPI itself before PHP ever sees it.
# RE-MEASURED 2026-11-12 on PRODUCTION: getGlpiConfig now answers 25. Left at
# 10, every file between 10 and 25 MB would have been skipped as TOO_BIG
# without an upload attempt, although GLPI accepts it. PHP's post_max_size is
# still unmeasured on production; a file it refuses comes back FAILED_UPLOAD
# and is listed on the Progresso tab among the files not migrated.
DOCUMENT_MAX_SIZE_MB = 25
DOCUMENT_MAX_SIZE_BYTES = DOCUMENT_MAX_SIZE_MB * 1024 * 1024

# Deduplication marker for documents, written into Document.comment.
#
# The same reasoning as `rdmfield` on container 15 (spec 9.1): Redmine and GLPI
# ids are independent, so the marker - not the id - is what proves a file was
# already migrated. GLPI is the authority; the SQLite map is a cache.
# Containers 16 and 26 have no marker field at all, which is why tasks rely on
# the local map alone; documents deliberately do not repeat that weakness.
DOCUMENT_MARKER_PREFIX = "rdmattachment:"

# Range used when pulling glpi_documenttypes in one call at preflight.
DOCUMENT_TYPE_FETCH_RANGE = "0-999"

# Deduplication marker for notes, written as the FIRST LINE of Notepad.content.
#
# A Notepad row has no comment column and no field of its own to hide a marker
# in, so the marker rides in the visible content. It stays on a line by itself
# because `_has_exact_marker` compares whole lines - `rdmnote:1559` must not
# match `rdmnote:155016`, the same substring trap `rdmattachment:` has.
#
# Note the asymmetry with documents: a Notepad row dies with its host item,
# while a Document survives the deletion of the project it was linked to. So
# this marker proves "this note is already on THIS item", never "this note
# exists somewhere in GLPI" - which is all the dedup needs.
NOTE_MARKER_PREFIX = "rdmnote:"

# Marker of the pointer note a root gets when one of its Faturamentos already
# belongs to ANOTHER root's project (decision of 2026-11-20, option 2). Same
# rules as rdmnote: first line on its own, scoped to the host item. Keyed by
# the Faturamento's issue id, so one root carries at most one pointer per
# invoice however often it is re-run.
SHARED_FATURAMENTO_MARKER_PREFIX = "rdmshared:"

# GLPI answers a list GET with only the first 15 rows unless a range is given.
# Measured 2026-08-10 against project 1277: it has 19 linked documents and the
# read-back reported 15. Anything that must see EVERY row of a search - the
# Document_Item links of one item, above all - has to ask for a range.
SEARCH_FETCH_RANGE = "0-999"

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
DEFAULT_DB_PATH = PROJECT_ROOT / "migration.db"
HTTP_TIMEOUT_SECONDS = 60

# Retentativas de TODA leitura do Redmine: issues, árvores e downloads.
#
# Medido em 2026-08-31, no lote HYDRO: RDM 19314 perdeu um anexo de 48 KB para
# um RemoteDisconnected, e o mesmo arquivo baixou na primeira tentativa poucos
# minutos depois. Uma queda em cerca de 550 downloads.
#
# Ampliado em 2026-11-19, por instrução do gerente ("quando o Redmine cair,
# tente de novo, no máximo 3 vezes"), depois do lote Telecom 3: RDM 17525
# falhou INTEIRO porque a queda veio durante a leitura da issue - caminho que
# não tinha retentativa nenhuma - e o anexo de RDM 17536 esgotou as 3
# tentativas antigas em 7 s. Agora: a tentativa original + até 3 novas, com
# pausas de 5, 15 e 30 s (50 s no total), longas o bastante para atravessar
# uma queda curta do servidor.
#
# Vale SOMENTE para falha de conexão. Um status HTTP - 404 em especial - não é
# repetido: significa que o Redmine não tem mais o arquivo em disco, que é dado
# real (visto nos 77 anexos de RDM 1240), e repetir só deixa a execução lenta.
REDMINE_RETRY_ATTEMPTS = 4  # 1 tentativa + 3 retentativas
REDMINE_RETRY_BACKOFF_SECONDS = (5, 15, 30)

# Range used when pulling a whole dropdown dictionary in one call (spec 6.3).
DROPDOWN_FETCH_RANGE = "0-999"


class ConfigError(Exception):
    """Raised when required configuration is missing or unreadable."""


@dataclass(frozen=True)
class Settings:
    """Runtime credentials and endpoints.

    Never log or repr() this object - it carries API tokens.
    """

    redmine_url: str
    redmine_api_key: str
    glpi_url: str
    glpi_user_token: str
    glpi_app_token: str

    def __repr__(self) -> str:  # pragma: no cover - safety net against leaks
        return "Settings(<redacted>)"

    __str__ = __repr__

    def secret_values(self) -> tuple[str, ...]:
        """Every value that must be scrubbed from any user-facing output."""
        return tuple(
            value
            for value in (self.redmine_api_key, self.glpi_user_token, self.glpi_app_token)
            if value
        )


REQUIRED_ENV_VARS = (
    "REDMINE_URL",
    "REDMINE_API_KEY",
    "GLPI_URL",
    "GLPI_USER_TOKEN",
    "GLPI_APP_TOKEN",
)


def load_settings(env_file: Path | None = None) -> Settings:
    """Read credentials from .env / environment.

    Raises ConfigError listing the missing variable names (names only - never
    values) so the CLI can render a PT-BR message.
    """
    load_dotenv(dotenv_path=env_file or PROJECT_ROOT / ".env", override=False)

    values = {name: (os.environ.get(name) or "").strip() for name in REQUIRED_ENV_VARS}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise ConfigError(", ".join(missing))

    redmine_url = values["REDMINE_URL"].rstrip("/")
    glpi_url = values["GLPI_URL"].rstrip("/")

    # Redmine and GLPI are two different servers; apirest.php belongs only to
    # GLPI. Catch the classic copy/paste mistake early (spec section 2).
    if "apirest.php" in redmine_url:
        raise ConfigError("REDMINE_URL")

    return Settings(
        redmine_url=redmine_url,
        redmine_api_key=values["REDMINE_API_KEY"],
        glpi_url=glpi_url,
        glpi_user_token=values["GLPI_USER_TOKEN"],
        glpi_app_token=values["GLPI_APP_TOKEN"],
    )


def load_yaml(filename: str) -> dict:
    """Load one of the YAML config files from config/."""
    path = CONFIG_DIR / filename
    try:
        with path.open(encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except FileNotFoundError as exc:
        raise ConfigError(str(path)) from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: {exc}") from exc

    if not isinstance(data, dict):
        raise ConfigError(str(path))
    return data
