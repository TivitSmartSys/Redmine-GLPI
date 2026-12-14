# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A one-shot CLI that migrates a single Redmine issue tree into a GLPI project
(project + tasks + two Fields-plugin containers), plus a batch runner and a web
panel over the same code path. The authoritative
specification is [INSTRUKCJA_Redmine_do_GLPI_2.md](INSTRUKCJA_Redmine_do_GLPI_2.md)
(Polish) — treat it as the source of truth; most modules cite it by section
number (`spec 6.5`, `spec 9.2`). [PROMPT_dla_Claude_Code.md](PROMPT_dla_Claude_Code.md)
holds the overriding scope decisions.

## Which instance this is — READ THIS FIRST

`.env` points at **production** (`smartsystemsitsm`) and has since 2026-09-03.
Almost every number written in this file between August 2026 and that date was
measured on the **test** instance, which was a different GLPI with different
ids. Where the two disagree, `config/settings.py` is right and carries the dated
measurement; this file is the one that went stale, and the entries below are the
ones that bit.

| | test instance | **production** |
|---|---|---|
| project container (Project) | 15 `camposadicionaisprojeto` dom | **23** `adicionalprojetosenel` tab (17 until 2026-11-12) |
| Faturamento container (`abadefaturamento`, tab, ProjectTask) | 26 | **18** |
| `document_max_size` reported by `getGlpiConfig` | 50 MB | **25 MB** (10 until 2026-11-12) |
| projects on the instance | 1274 | 1028 |
| roots migrated by this tool | 171 + others | **7** |

**Container 15 exists on production and belongs to someone else** —
`adicionaltarefamp`, a dom container on ProjectTask — and container 26 does not
exist at all. So the old ids did not fail loudly; they would have read and
written real rows of the wrong container. Prose below that says "container 15"
or "container 26" is describing the test instance at the date given, and the
constants to trust are `CONTAINER_ID_ADDITIONAL_FIELDS` and
`CONTAINER_ID_FATURAMENTO`. Since 2026-09-10 every user-facing string
interpolates those constants rather than a transcribed number, pinned by
`tests/test_container_labels.py`.

`DEFAULT_ENTITY_ID` is 75 and that is correct here: verified live 2026-09-10 to
resolve to `TIVIT > SMART SYSTEMS`. It was not touched by the production refit,
so it was worth checking; it survived the check.

**The project container moved to 23 on 2026-11-12** (measured live). The admin
created container **23** `adicionalprojetosenel` ("Projetos Enel", type
**tab**) and deactivated 17. Same 22 fields, but every non-dropdown one carries
the `two` suffix — including the dedup marker, **`rdmfield` → `rdmfieldtwo`**;
dropdowns kept their names and share 17's dictionaries. Prose below that says
"container 15/17" or `rdmfield` means the project container and its marker;
trust `CONTAINER_ID_ADDITIONAL_FIELDS` and `MARKER_COLUMN`.

**Container 17 is still read, never written.** It holds the markers of the 11
roots migrated before the switch (GLPI 484, 945, 1032–1038, 1041, 1043).
`MARKER_SOURCES` lists both containers and every marker reader — dedup, the
batch's pending sweep, Progresso, `reset_migration.py` — goes through it, so
those 11 stay visible as migrated. `tests/test_marker_column.py` pins both
that and the mapping↔`MARKER_COLUMN` agreement. Because 23 is "tab", nothing
validates its values inside `POST /Project` any more.

**There is no phase 0 on production.** See the batch section — `purge_import.py`
is retired and refuses to run.

## Commands

```powershell
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

python main.py --issue 20238                        # dry-run (default) — writes nothing
python main.py --issue 20238 --report report.txt    # dry-run + save the plan report
python main.py --issue 20172 --apply                # writes, after an interactive "sim" confirmation
python main.py --issue 20172 --apply --yes          # non-interactive confirmation (pipelines)
python main.py --issue 20238 --db path\to\other.db  # override the SQLite map (default: migration.db)
python main.py --issue 16467 --apply --skip-attachments  # no file uploads (still reported)
python main.py --issue 16467 --apply --skip-notes        # no Notepad rows (still reported)

python audit_coverage.py                # dropdown coverage audit, tracker 14 (read-only)
python audit_coverage.py --tracker 42

python migration_status.py                       # progress table in the terminal (read-only)
python migration_status.py --html reports/status.html --out reports/STATUS.md
python migration_status.py --verify              # also compares each tree against Redmine (slow)
python migration_status.py --from-cache          # re-render the last read, touching nothing
python migration_status.py --verify --workers 4    # same reads over 4 sessions (~5,900 projects)
python migration_status.py --pending-files reports/PENDENTES.md   # attachments GLPI refused

python reset_migration.py --issue 16467              # diagnose only — deletes nothing
python reset_migration.py --issue 16467 --apply      # forget the migration, after "sim"
python reset_migration.py --issue 16467 --local-only # clear the SQLite map, leave GLPI alone

python retry_files.py --issue 4705                   # dry-run: files of a MIGRATED root to re-check
python retry_files.py --issue 4705,15459 --apply --yes # re-send the ones GLPI does not have
python retry_files.py --issue 2443 --complete --apply --yes  # finish a shell project (POST landed, answer lost)
python link_shared_faturamentos.py [--apply]           # pointer notes for shared Faturamentos
python repair_faturamento_rows.py --from-log <batch log> [--apply]  # fill refused Faturamento tabs

python serve.py                           # web panel on http://127.0.0.1:8000 (opens a browser)
python serve.py --port 8123 --no-browser  # same, without the browser
python serve.py --db path\to\other.db     # override the SQLite map

python migrate_batch.py --project operacao-cemig             # dry-run, one Redmine project at a time
python migrate_batch.py --project hydro --apply --limit 20    # writes, first 20 pending roots only
python migrate_batch.py --project projetos-telecom --apply --yes  # non-interactive confirmation
python migrate_batch.py --project hydro --resume <run-id>     # retomada: retries pending + failed
python migrate_batch.py --project projetos-telecom --issues 2109,20802 --apply  # only these roots (must be pending roots of --project)
python migrate_batch.py --project hydro --db path\to\other.db # override the SQLite ledger
python migrate_batch.py --project hydro --reports out\dir     # override the reports directory (default: reports)
python migrate_batch.py --project hydro --apply --skip-attachments --skip-notes  # same flags main.py takes, per item
```

`purge_import.py` still exists and is **retired** — it prints why and exits 2
whatever flags it is given. Do not reach for it; see the batch section.
`--purge-record` on `migrate_batch.py` is the vestige of that phase and now has
nothing to fold in.

`retry_files.py` (2026-11-20) re-sends the files of a root that IS migrated
but lost some uploads — a GLPI or network drop mid-run (RDM 4705 lost six to
a DNS outage in Telecom batch 7). It rebuilds the plan, fills every GLPI id
from `migration_map`, and runs only `apply_notes` + `apply_attachments`; both
dedup by marker, so existing rows come back `DEDUP_GLPI` and nothing is
created twice. It then replaces the root's latest apply report (old one kept
as `RDM<n>.txt.<ts>.orig`, which the dashboard's `*.txt` glob ignores) so the
Progresso tab stops listing files that are now in GLPI. A file Redmine answers
with 404/500 stays on the list — RDM 17536's `.xlsb` gets HTTP 500 every time.

`reset_migration.py` exists because deleting the project in GLPI does **not**
unblock a re-run: the container-15 row carrying `rdmfield` outlives its project,
so `check_already_migrated` keeps finding it. It clears both caches — the
orphaned marker and the `migration_map` rows, whose ids it reads from Redmine
because the table cannot reconstruct a tree on its own. Those ids include the
**attachment** ids and the **journal** ids: a `Document` row is keyed by the
attachment and a `Notepad` row by the journal, not by the issue, so listing
issue ids alone would leave every document and every note row behind. It refuses
while the host project is alive; a project in the trash counts as orphaned.

Exit codes: `0` ok, `1` failed/aborted, `2` configuration error.

There is a pytest suite (`python -m pytest tests -q`, **390 tests**) covering the
confirm gate, the summary figures, the VARCHAR(255) truncation, the client→entity
map, the CEMIG scope rules and the root-tracker guard, the creation-date shift,
and the attachment and
note phases — host assignment, each section's own arithmetic, the line-anchored
markers and apply degradation. There is no linter or build step.

The 2026-09-10 audit added five files, each pinning a defect it found:
`test_purge_disabled.py` (the retired phase 0 cannot reach the network),
`test_glpi_search_range.py` (extended: the document and container-row reads ask
for a range, like the marker read always did), `test_faturamento_dedup.py` (an
invoice reachable by both paths is planned once), `test_cli_error_routing.py`
(a refusal mid-run is not reported as a credentials problem), and
`test_container_labels.py` (no user-facing string carries a transcribed
container number).

Real
verification is the dry-run against the test list in spec section 1a — notably
`20238` (minimal), `18620` (out-of-scope child rule, tracker 41), and `20156`
(a tracker-18 child, in scope since 2026-08-06).

Most of that list was migrated **on the test instance** and does not exist on
production, so the dry-run runs them end to end again. `20438` and `20441` each
have a tracker-15 partner by relation and were the ones re-verified live on
2026-09-10; `19403` has seven tracker-18 children.

Credentials come from `.env` (copy `.env.example`). `REDMINE_URL` is a bare host;
`apirest.php` belongs to `GLPI_URL` only — `load_settings()` rejects that mix-up.

## Architecture

The pipeline is strictly read → plan → report → (optionally) write, and
[main.py](main.py) is the only place the phases meet:

1. **Preflight** (`run_preflight`, spec 9.0) — GLPI session, Fields-plugin
   rights (`ERROR_RIGHT_MISSING` is a hard stop), one GET per dropdown
   dictionary into `GlpiClient._dropdown_cache`, Redmine reachability.
2. **Dedup** (`check_already_migrated`, spec 9.1) — searches GLPI for the
   `rdmfield` marker. Redmine and GLPI ids are independent, so the marker, not
   the id, is authoritative. v1 refuses to touch an already-migrated project.
3. **Plan** (`build_project_plan`) — reads the whole tree, produces a
   `ProjectPlan`. Pure; nothing is written.
4. **Report** (`report/reporter.py`) — always rendered before any write.
5. **Apply** (`apply_plan`) — only with `--apply` + confirmation.

Module roles:

- [clients/](clients/) — `RedmineClient` (`X-Redmine-API-Key`) and `GlpiClient`
  (context manager: `initSession` → `Session-Token`/`App-Token` → `killSession`).
  `GlpiClient` also owns the dropdown cache and the container-row helpers.
- [transform/tree.py](transform/tree.py) — assigns each node a `Disposition`
  (PROJECT / TASK / FATURAMENTO / SKIPPED).
- [transform/mapper.py](transform/mapper.py) — applies `config/mapping.yml`,
  returning both a payload and a `FieldRecord` per field.
- [transform/faturamento.py](transform/faturamento.py) — finds tracker-15
  issues linked to the root via relations. The other path (a tracker-15
  descendant) is handled by the tree walk. **The two paths can reach the same
  issue**, and `build_project_plan` now passes the tree's ids as
  `already_planned` so it is not migrated twice (2026-09-10). Left unguarded,
  the second copy reused the first copy's ProjectTask through the local map and
  then wrote a *second* container row on it — `create_faturamento_row` has no
  update branch and that container has no dedup marker, so nothing downstream
  could have caught it. Measured on 150 Telecom roots the same day: none has a
  tracker-15 child at all, so this was latent rather than active. The sibling
  guard had been in place for files since attachments landed, which is what
  made the gap visible.
- [transform/attachments.py](transform/attachments.py) and
  [transform/notes.py](transform/notes.py) — plan the files and the notes. Both
  pure. `notes.py` imports `host_for`/`item_label` from `attachments.py` rather
  than repeating them: the disposition→host rule is one rule and must not drift.
- [resolve/](resolve/) — status, user, dropdown and entity name→id lookups; all
  four return `None` on a miss rather than raising or inventing a value.
- [store/db.py](store/db.py) — SQLite `migration_map` for idempotence and
  resumability. A cache and crash guard, *not* a replacement for the GLPI
  `rdmfield` check.
- [report/messages.py](report/messages.py) — every user-facing string, plus
  `register_secrets()` / `redact()`.

### Write order (fixed by spec 9.2)

`POST /Project` → container-15 row → tasks parent-before-child → per Faturamento
a `POST /ProjectTask` then its container-26 row → **notes** (step 5) →
**attachments** (step 6). Tasks always set `projects_id` to the root project;
`projecttasks_id` comes from the parent's entry in `plan.glpi_ids`.

Step 4 also registers each Faturamento task in `plan.glpi_ids` — it used to keep
the id only on the item, which left a Faturamento's files unable to find their
host (and the tree in the report showing no GLPI id for those rows).

**Notes before attachments, and the order is load-bearing.** It was the other
way round when the notes phase landed on 2026-08-11 and was reversed the same
day: a file that arrived with a Redmine note is linked to that note's `Notepad`
row, so the row has to exist first. `apply_notes` records every id it produces
in `plan.glpi_notepad_ids` (keyed by **journal** id — a separate map from
`glpi_ids`, which is keyed by issue id and would otherwise answer a journal
lookup with an issue's project). Attachments stay last because by then every
possible host exists: project, task, and note.

Step 5 needs no `RedmineClient` — the journal text came down with the tree
during the plan phase — which is why `apply_notes` takes no source client while
`apply_attachments` does.

### Attachments → GLPI Documents

Opened 2026-08-10; spec section 3 had deferred them ("`Documentos` — poza
zakresem v1"), so nothing here comes from the spec.

A Redmine attachment becomes a `Document` linked through `Document_Item` to the
item its issue became: root → the Project, tracker 18/41 → their ProjectTask,
tracker 15 → its Faturamento ProjectTask (container 26 has no file column, so
the files hang off the task itself). An attachment on an out-of-scope issue is
**reported and not migrated** — the same rule as the issue itself.

[transform/attachments.py](transform/attachments.py) plans this and is pure:
the dry-run takes filenames and sizes from the Redmine metadata and downloads
nothing. `--skip-attachments` still lists every file, marked as skipped.

Verified live 2026-08-10 (GLPI 11.0.6) by uploading one file to a throwaway
project/task and purging it: `POST /Document` over the legacy `apirest.php`
works, and so does a `Document_Item` link whose `itemtype` is `ProjectTask` —
which had zero rows on the instance, so it was genuinely untested. `document`
right is 255, `document_max_size` was 50 MB **on the test instance**, and
`glpi_documenttypes` has 76 rows including `.xlsb`/`.msg`/`.eml`/`.ods`, all four
of which RDM 16467 needs. Production reads `document_max_size = 10` (re-measured
2026-09-03), which is what `DOCUMENT_MAX_SIZE_MB` now carries.

Neither number is the effective limit — PHP's `post_max_size` is lower still and
rejects the upload after GLPI has accepted it. See the `post_max_size` trap below
before trusting either.

**Documents have a dedup marker; tasks still do not.** `Document.comment` carries
`rdmattachment:<attachment id>` on its own first line, and
`find_document_by_marker` is the document twin of `find_by_rdmfield`. GLPI is the
authority, `migration_map` (itemtype `Document`, `redmine_id` = the *attachment*
id) is the crash guard. Losing `migration.db` therefore cannot duplicate files,
which is exactly the exposure the ProjectTask containers still have.

**That guarantee was not actually held until 2026-09-10, and the twin is where
it broke.** `find_by_rdmfield` asks for a `range`; `find_document_by_marker` did
not, so it read the first 15 rows GLPI returns by default. The comment search is
a substring match like every other one here, and a short attachment id collides
heavily — `rdmattachment:293` matches 180 documents in the id range 1..40000.
The exact row then sits outside the window, the lookup answers "no such
document", `_migrate_one_attachment` falls through to the upload branch and the
file is stored a **second** time. Redmine's attachment ids run from 2011
onward, so the short low ids belong to the oldest issues of the Telecom backlog,
which is most of the work still to do. `get_container_rows` carried the same
omission and was fixed with it — there it was safe by arithmetic rather than by
design, since no five-digit project id exists on this instance yet.

The lesson generalises: **when a read is given an exact-match filter because
searchText is a substring match, it needs `full_range=True` in the same breath.**
The filter and the range are one defence, not two, and the codebase had the
reasoning written out at length on one call site while its twin went without.

Proven end to end on 2026-08-10 with RDM 16467 → project 1277: 23 files
uploaded (19 on the project, 3 on the Compras task 14107, 1 on the Faturamento
task 14109), then `apply_attachments` re-run against an **empty** SQLite map —
23/23 came back `DEDUP_GLPI`, nothing was uploaded and no link was duplicated.

### Notas → GLPI Notepad

Opened 2026-08-11, the last content phase. The spec does not mention journals at
all, so like attachments nothing here comes from it.

**Text is what makes a journal entry a note.** A `Notepad` row — the "Notas" tab
— is written for a journal entry with text, on the item its issue became, by
exactly the host rule the files follow. Everything else is *histórico*: a status
change, a custom-field edit, **or a file uploaded with no comment beside it**.

That last case was briefly migrated as a note (2026-08-11) and reverted the same
day on the manager's instruction: in Redmine, attaching a file creates a journal
entry that very often has no text at all — RDM 17582 has nine, RDM 18826 three —
and writing those as notes puts bare uploads into the Notas tab, where they read
as history leaking in. **Do not re-open this by pointing out that the file then
has no note to hang on.** It does not need one: every attachment is linked to
its project or task regardless, which is what the Documentos tab shows.

History entries are **not** listed one per line either — they get one aggregate
count per host in report section 9, so nothing vanishes without the reader
seeing it. A note on an out-of-scope issue is reported and not migrated.

A note's text is copied verbatim. Everything the migration adds rides in a
header above it: the marker, the provenance, the author and date, `[NOTA PRIVADA
no Redmine]` when the source entry was private, and the names of the files that
arrived with that note. **Private notes are migrated with that visible tag** —
a product decision taken 2026-08-11; GLPI's Notepad has no privacy flag, so
saying so in the text is the only honest option. The filename line stays even
though the files are attached for real: an upload that fails would otherwise
leave no trace in the note at all, and the note's content must not depend on the
outcome of a step that has not run yet.

Plain text is correct here — verified in the UI on project 1280: GLPI honours
the line breaks, so there is no reason to generate HTML and no reason to hide
the marker.

### A note's file: one Document, two links

A `Notepad` row can hold a file. Confirmed 2026-08-11 by reading a note a user
created by hand in the GLPI UI (Notepad 50 on project 1269): the file became
`Document` 170 and the link is **`Document_Item{documents_id: 170, itemtype:
'Notepad', items_id: 50}`**. There is no `#tag#` in the content — GLPI renders
the list from `Document_Item`. The API accepts the same row (verified against a
throwaway Notepad the same day; GLPI fills `entities_id` itself).

GLPI's UI links that file to the note **only** — `document_links('Project',
1269)` was empty. **The migration deliberately does not copy that.** Closed
decision 2026-08-11: a file is always linked to its project or task, so the
Documentos tab lists every file of a project in one place, and a file that came
with a text note gets a **second** link to that note. One Document, two links,
no duplicated bytes. Linking only to the note hides the file from the tab people
actually browse.

Two details worth keeping:

- `PlannedAttachment.host_itemtype` always names the **item**, never `Notepad`;
  the note is an addition resolved at apply time from `host_journal_id` via
  `plan.glpi_notepad_ids`. `_link_all_hosts` does the item link first and
  **swallows a failure of the note link** — the document is already on the
  project by then, so one broken note must not mark a migrated file as failed.
- The note↔file association exists **only** in the journal's `details` rows
  (`property: "attachment"`, `name` = the attachment id, `new_value` = the
  filename). The issue's flat `attachments` list cannot answer which note
  brought what. `journal_by_attachment` reads those same rows from the other
  side — and indexes **only journals that carry text**, since only those become
  notes.

Proven end to end 2026-08-11 with RDM 17582 → project 1283: 6 notes written (the
six journal entries that carry text; the nine bare uploads stayed history), 11
files on the project's Documentos tab and 1 on the Faturamento task's — which
has **no** notes at all, exactly as intended. An earlier run of the same issue,
before the rules were corrected, proved the dedup side: with the `Notepad` and
`Document` rows removed from the SQLite map, 16/16 notes and 12/12 files came
back `DEDUP_GLPI` with no row and no link duplicated.

**The second link is proven live since 2026-08-12** — RDM 20472 → project 1287,
the case CLAUDE.md had carried as untested because RDM 17582's text notes carry
no files. Its journal 164828 has both text and a file: `Notepad` 74 was written,
the three attachments became Documents 180/181/182, and **181 is linked twice** —
to the project and to Notepad 74 — while the run uploaded three distinct
documents, not four. Proven under the entity feature too: project, container row
and all three documents read back in entity 6 (EGP BR, from Cliente "GPG").
Worth knowing for the next reader: a `Notepad` row read back over the API has no
`entities_id` key at all, and the link works regardless.

Verified live 2026-08-11 (GLPI 11.0.6): `GET /Project/<id>/Notepad` and
`GET /ProjectTask/<id>/Notepad` both answer with a list, `GET /Notepad` returns
rows for both itemtypes, and a flat `POST /Notepad` carrying
`{itemtype, items_id, content}` was accepted for both hosts — row 4 on Project
1277 and row 5 on ProjectTask 14107, each read back and purged again.
`getActiveProfile` has **no `notepad` key at all**: a Notepad row rides on the
host item's own right, so unlike container 26 this needed no grant.

Proven end to end on 2026-08-11 with RDM 1240 → project 1280: 37 notes written
(36 on the project, 1 on the Faturamento task of RDM 1126, reached by relation),
then `apply_notes` re-run against a Notepad-free SQLite map — 37/37 came back
`DEDUP_GLPI`, nothing was written and the project still held exactly 36 rows.
Thirty-six is also the number that proves `notepad_rows` asks for a `range`: a
truncated read would have seen 15 and duplicated the other 21.

**Notes have a dedup marker; tasks still do not.** `Notepad.content` carries
`rdmnote:<journal id>` on its own first line and `find_notepad_by_marker` is the
note twin of `find_document_by_marker`, with one deliberate difference: it is
scoped to a single host item. A Notepad row cannot outlive the item it hangs
off, so "already migrated" can only ever mean "already on this item" — which is
also why `reset_migration.py` has nothing to clean on the GLPI side for notes,
only the local map.

### The creation date comes from `created_on`

Opened 2026-08-27, and it is the smallest phase in the file: two entries in
`mapping.yml` and one transform. Redmine's `created_on` — a plain **attribute**
of the issue, not a custom field — becomes `date_creation` on the Project and on
every ProjectTask. It arrives with every issue the plan already reads, so unlike
`journals` and `attachments` it needed no change to any `include` list.

**GLPI honours `date_creation` on POST.** Verified live 2026-08-27 (GLPI 11.0.6)
on a throwaway project 1297 and task 14215, both created with
`2011-03-04 09:08:07` and both reading it back unchanged before being purged.
`CommonDBTM::add()` does *not* stamp the server clock over a value supplied in
the input, so there is no repair `PUT` and no second write anywhere in
`apply_plan` — the value simply rides in the same payload as `name` and
`content`.

**The value is shifted, and that is the only judgement call here.** Redmine's
REST API answers in UTC with a `Z`; this GLPI's server clock runs at **UTC-3**,
measured in the same probe (`date_mod` `2026-08-27 10:35:24` while UTC read
13:35). Copying the string verbatim would file every project three hours ahead
of the timestamps GLPI writes for itself, and a whole **day** late for anything
created after 21:00 local. `REDMINE_TO_GLPI_UTC_OFFSET_HOURS` in
`config/settings.py` is the single number to change if GLPI moves to a server on
a different clock.

It is a fixed offset rather than a timezone database on purpose: `zoneinfo` has
no `tzdata` on this machine, and the dependency would buy exactly one hour of
accuracy on issues created during Brazilian DST — abolished in 2019, so 2016-2018
summers only — on a column GLPI does not even show in its own forms.

`datetime` is deliberately **its own transform**, not a widened `date`. `date`
cuts the clock off, which is right for `plan_start_date` and `plan_end_date`;
merging the two would teach those columns about timezones they have no business
knowing. An unparsable value is `UNRESOLVED` and writes nothing, exactly like a
bad `date`.

**The 20-odd projects migrated before this date are not fixed by it** (1265-1292
carry the date of their own migration). Backfilling them would be a separate
run, and nothing in the code does it today.

### The project's entity comes from `Cliente`

Opened 2026-08-12. Until then `entities_id` was never sent and every project
landed in the API session's own entity (75). The client→entity map is
[config/entity_map.yml](config/entity_map.yml), from a spreadsheet supplied by
the manager and confirmed with its author; the design is in
`docs/superpowers/specs/2026-08-12-entity-mapping-design.md`.

**The map is keyed on `completename`, not on the id.** The spreadsheet's ids are
from the TEST instance ("ID GLPI TESTE"), so hard-coding them would file
projects into unrelated entities the moment this runs elsewhere — silently,
because nothing would fail. `id_teste` survives only as a cross-check that
preflight warns about. Verified 2026-08-12: all 37 completenames resolve on the
test instance and match their `id_teste`, 37/37.

**Preflight widens the session to the whole tree, and a failure is a hard stop.**
`POST /changeActiveEntities {entities_id: 0, is_recursive: true}`. The reason is
not this project's own fields — it is dedup. A fresh session is active in entity
75 and sees exactly three entities, so `find_by_rdmfield` **cannot see** a
project filed anywhere else: measured 1 hit root-recursive, 0 hits from 75, for
the same marker. A narrowed session does not break dedup loudly, it migrates a
duplicate of every project that already exists — including all of 1265–1283,
which sit in 75 while their client now points elsewhere. `reset_migration.py`
does the same widening for the same reason.

Everything else inherits: verified live that the container-15 row, the
ProjectTask and its container-26 row all take the project's entity. Documents do
**not** — see the trap below.

**A client with no entity is not an error.** The project is created in
`DEFAULT_ENTITY_ID` (75) and the report says why. Five outcomes, all on the
existing `Outcome` enum: `WRITTEN`, `EMPTY_SOURCE`, `NO_COUNTERPART` (a name
outside the map, *and* the five the sheet marks "Nao sera migrado"),
`UNRESOLVED` (the map names an entity this GLPI does not have). Note what is
missing: **`NEVER_WRITE` is not usable here.** Those records live on
`plan.never_write`, which `all_records()` deliberately excludes, so one placed in
`core.records` would leave the section-7 sum short of its total — the single
number the report exists to guarantee.

Measured on the live data (5594 tracker-14/42 issues, 2026-08-12): every root
issue carries a `Cliente`, 28 distinct values, and **1060 of them (19%) have no
entity** — COELCE 481, AMPLA 456, CGTF 48, NEOENERGIA 8, COSERN 8, ENEVA/MPX 5,
ENPECEL 1. COELCE and AMPLA are the former names of ENEL CE and ENEL RJ and are
deliberately not aliased, the same closed decision as in `mapping.yml`: the
migrator must not decide that two client names are the same company. If the
business decides otherwise, the fix is two names added to `entity_map.yml`, not
code.

**Spelling in the map is measured, not transcribed.** The source PDF uses an en
dash ("ENEL RJ – Cabeamento"); Redmine and GLPI both use a plain hyphen, and
matching is exact after `.strip()` + casefold, so the transcribed form would
never have matched — 53 issues' worth. Re-sweep the live values before trusting
any hand-edit of that file.

Proven end to end 2026-08-12 with RDM 20438 → project 1286. Project,
container-15 row, Faturamento task, container-26 row and all four documents read
back with `entities_id: 70`; the re-run refused as already migrated, and
`reset_migration.py` found the project in its new entity.

**The `POST /Project` input carries the container-15 values** — see
`project_create_payload` in [main.py](main.py). Container 15 is type "dom", so
its fields belong to the Project's own form and the plugin validates its
mandatory columns inside the Project's add hook, reading them from the Project
input. Sending core columns alone makes GLPI reject the project itself with
`ERROR_GLPI_ADD "Alguns campos obrigatórios estão vazios : …"`. The plugin then
creates the container row from that same input, so `write_additional_fields_row`
takes its update branch — which is what fills in the columns the plugin skips,
`rdmfield` among them.

Container 26 is type "tab" and is written straight to the container itemtype
over REST, a path that never reaches the plugin's `validateValues()`. Its five
mandatory flags therefore do **not** refuse the write; a missing value only
leaves the row incomplete. Report section 5 keeps the two cases in separate
blocks and must stay that way. If GLPI rejects a container-26 row, apply
degrades: keep the task, report the values, do not abort.

### The web panel — `serve.py`

The same pipeline behind a browser, on localhost only. `web/jobs.py` runs one
job at a time in a worker thread and streams its stdout to the page over SSE;
the CLI's `input()` gate becomes an HTTP request releasing a
`threading.Event`, blocked **inside** the open session so the plan the operator
approved is the object that gets written.

Both workers are transcriptions, not reimplementations: `_run_migration`
follows `main.main()` and `_run_batch` follows `migrate_batch.main()`, in the
same order, with the same single preflight. No migration logic lives under
`web/`.

Four views plus **Lote**, added 2026-09-08. Lote picks one Redmine project,
optionally caps the queue, and runs the pending roots through `batch.runner`.
Three things it does that the CLI does not need:

- **Progress is a callback, not parsed text.** `run_batch` takes an optional
  `on_item(position, total, issue_id, state, detail)`, called where the ledger
  is already marked. Scraping stdout would make the report's wording
  load-bearing for the UI. `_notify` swallows a raising callback: it fires
  *after* the item is committed to GLPI, so letting it propagate would hand a
  finished migration to the loop's broad `except` and record it as `failed` —
  which `--resume` would then retry, duplicating it.
- **The event log is bounded for a batch only.** `main.py` prints from 65
  sites; 5451 roots is hundreds of thousands of events pinned for the run.
  `_EventLog(max_log_events=…)` drops old `log` events and never structural
  ones, so the progress table and its arithmetic survive. Indices stop being
  list positions once trimming starts, which is why every read goes through
  `bisect` — a reconnecting tab whose cursor points into a hole gets the oldest
  retained event instead of an empty stream.
- **Resume is driven from the ledger.** `BatchLedger.runs()` lists every run
  with its state counts; `resume_batch` takes the project from `run_label()`,
  never from the request, and an unknown run id is a 404 rather than an empty
  queue that reads like success.

**A finished run is addressed by its run id, never by its job id.** Fixed
2026-09-08 after the report of a previous batch became unreachable on a page
refresh. Nothing had been lost - the files were on disk the whole time - but the
summary hung off `/api/jobs/<job id>/report`, and a job lives only in
`JobManager._jobs`, in memory, pruned at `MAX_RETAINED_JOBS`. The durable
identity is the **run id**, which names both a ledger row and a
`reports/<run-id>/` directory. `/api/batch/runs/<run>/summary` and
`.../items` are keyed on it, so a past run reopens after any refresh or
restart; the runs table now renders **Ver relatório** unconditionally, because
the row that led nowhere was precisely the fully successful run, whose
`resumable` is 0.

**The run's printed transcript is a third artefact, and it is written to
disk.** Added 2026-09-08 for the same report: the console text - the order
roots were taken in, the GLPI id each became, every warning printed while
applying - is neither the counts (`resumo.txt`) nor the plan (the per-item
reports), and it lived only in `_EventLog`. The CLI never persisted it either;
the August 2026 runs were captured by hand with a shell redirect, which the
panel has no equivalent of. `_LineWriter` now tees stdout to
`reports/<run-id>/console.txt`, served by `/api/batch/runs/<run>/console`.

Three things about it are deliberate. It is **line-buffered**, so a run that
dies halfway still leaves everything it printed - which is when a transcript is
worth most. It is **complete even though the in-memory log is capped**, which
is what makes `MAX_BATCH_LOG_EVENTS` an honest trade rather than data loss. And
the sink is attached **mid-run**, because the run id does not exist until the
queue is built, so the lines printed before it - the mode line and the whole
preflight - wait in a bounded `_pending` buffer that only a batch job fills.
A run with no transcript answers **404** rather than a reconstruction: the
transcript's value is being what was actually printed.

The summary route prefers the `resumo.txt` on disk - that is the record the run
actually wrote - and regenerates from the ledger when the file is absent.
Regeneration is exact rather than approximate: `render_summary` reads nothing
but the ledger, the same source the original write used. `run_exists` stays the
allow-list on both routes, so a `reports/` directory whose run id this ledger
never issued is **not** served: the August 2026 CLI runs sit in the backup
database and correctly answer 404.

**The panel deliberately exposes no skip flags.** `--skip-attachments` and
`--skip-notes` stay CLI-only, for both workers: they are debugging switches,
and a checkbox on a 5451-item write run is one misclick from a silent partial
migration. Files and notes are always migrated.

Per-item reports land in `reports/<run-id>/RDM<id>.txt` and `resumo.txt` beside
them — the same paths `migrate_batch.py` writes, so a run driven from the panel
leaves the same record on disk as one driven from the CLI. The report route
validates `run_id` against the ledger before it names a directory.

### The Progresso tab — one renderer, three destinations

Added 2026-09-09. `migration_status.py` already produced the whole page; what
it lacked was a way in. The tab is a frame around it, not a second
implementation: `/api/status/page` calls the same `render_html()` the CLI
calls, so the tab, `reports/status.html` and anything published from it can
never disagree. That is what the `<iframe>` buys, and it is the whole reason
the table is not rebuilt in `app.js`.

**The tab reads the cache, never the instance.** A scan of 684 projects took
~45 minutes on 2026-08-31; opening a tab cannot cost that. `/api/status/refresh`
is what re-reads, as an ordinary job — same console, same stream, and the same
one-job-at-a-time gate, so a scan cannot race a batch for the GLPI session.
There is **no apply mode on this path and there must never be one**: every call
`_run_status` makes is a GET, on both sides.

**The denominator is measured, not transcribed.** `SCOPE_ROOTS` is now a
last-resort fallback. Measured 2026-09-09, nine days after it was written: the
real counts were 6 / **183** / **5460** against the constant's 6 / 171 / 5451 —
HYDRO alone had grown by 12 roots. A percentage over a transcribed total is
wrong the day after it is written and gets worse. `measure_scope()` costs ~100 s
(Telecom is 55 pages of 100 issues) against a read measured in hours.

**Report what the instance holds, not only what we wrote.** Production holds
1028 projects, **789 of them named "RDM &lt;n&gt;" with no marker at all** — the
2026-06-06 import, which is not this tool's work and, unlike the test instance,
was never purged here. The page says 7 while the GLPI UI shows ~800 RDM-looking
projects, so the number rides in its own tile and its own sentence. Without it
the panel reads as broken, which is the opposite of what it is for.

`count_imported()` subtracts marker hosts rather than matching names alone, and
that is not defensive coding: real Redmine subjects cite other tickets, and RDM
18557 — migrated by this tool — is called "RDM 18291 - Cascavel | 3 instalações
de rádio". Counting by name would file our own projects among the import.

Measured state on 2026-09-09: **7 roots migrated** — all six CEMIG (GLPI
1033-1038) plus RDM 20589 (GLPI 1032, tracker 14). HYDRO is **0/183**: the 171
migrated in August were on the test instance and do not exist here.

**Where the cache lives is configuration, not a constant.** Fixed 2026-09-10
after production answered `[Errno 30] Read-only file system: 'reports'`: the job
wrote through `migration_status.CACHE_PATH`, a module-level path relative to the
working directory, while every other writer in `web/jobs.py` goes through
`self._reports_dir`. Both the job and the tab's route now use the configured
directory, and `wsgi.py` reads `MIGRATION_REPORTS_DIR` the way it already read
`MIGRATION_DB_PATH`.

**That bug hid a bigger one: Lote had the same fault.** The configured default is
also `reports`, relative to an application directory systemd mounts read-only, so
a batch would have died on the identical `mkdir` — after preflight and a full
pending sweep, having migrated nothing. `JobManager.ensure_reports_dir()` is
therefore called first in **both** workers: it creates the directory, writes a
probe file and deletes it, and raises `ReportsDirUnwritable` naming the path and
the variable. `_guard` treats that exception like `ApiError` — the message is
already an instruction, and wrapping it in "Erro inesperado" buried it. The probe
is a real write because `os.access` lies on a read-only mount.

**Not measured is "?", never 0.** A cache written before this change carries no
`scope` and no `imported` key, and the page says so rather than claiming the
instance holds nothing — the same rule as the table's "sem mapa" column.

**Failures, warnings and unmigrated files are on the page since 2026-11-12.**
Before that the tab showed only what *had* migrated: the ledger was never read
and the file list was CLI-only. `collect_findings()` builds three tables from
two **local** sources — the `batch_item` ledger (roots whose *last* state is
`failed` and that still have no marker) and the per-item **apply** reports
(`[AVISO]` lines, and every section-8 file marked FALHA, *grande demais* or
*NÃO MIGRADO*). It costs no GLPI call, so `/api/status/page` computes it per
request: a batch that just finished shows up without a rescan. Four rules:

- **Only runs the ledger knows.** The local `reports/` mixes August runs on the
  *test* instance with production ones; a list built from all of it would ask
  someone to hand-upload files of projects production does not have.
- **Only apply reports, latest per root.** A dry-run lists every big file as
  unmigrated without having tried anything.
- **TOO_BIG counts.** It used to be left out, which hid exactly the files that
  need a manual upload.
- **A 404 is not a manual upload.** `FAILED_DOWNLOAD` whose reason is a 404
  becomes *removido do Redmine* (`KIND_GONE`) and stays out of the actionable
  count; a dropped connection stays *falha ao baixar*. Measured 2026-11-18: all
  937 COELCE/AMPLA roots (2015-2017) have their files gone from Redmine's disk
  (RDM 2109 → GLPI 1063, 3/3 files 404), and counting them as "send by hand"
  would bury the few files that can still be sent.
- **Labels come from `REPORT_ATTACHMENT_STATUS`**, the table the report writes
  them from, and the host regex accepts any kind — "Faturamento RDM n" was
  missed before and its files were credited to the previous task.

**A DIVERGE explains itself since 2026-11-18.** `explain_divergence()` crosses
each diverging row with its root's findings and gives it one of three states:
**EXPLICADO** (every missing file answered 404 — nothing to do), **AÇÃO** (the
gap is fully listed and some of it can still be sent by hand, or a note was
refused), **DIVERGE** (the reports do not account for the gap — typically
something added in Redmine after the migration). The pill opens a detail row
with the reason, the files and links to the GLPI project and the Redmine issue
(`page_links()`); the files table links back via `#rdm-<n>`. The "Divergem"
tile counts AÇÃO + DIVERGE and names the explained ones beside it — the 937
COELCE/AMPLA roots would otherwise bury the few that need a person.
`_fill_expected` now counts only what the plan writes: out-of-scope children
(`Disposition.SKIPPED`) are left out, so they no longer read as a DIVERGE.

**A Faturamento shared by several roots lives in ONE project** (measured
2026-11-20). Faturamentos RDM 15416-15419 are linked by relation to twelve
Telecom roots; 15476 and 15721 to two each. A GLPI ProjectTask belongs to one
project, so the first root migrated (RDM 15415) got the tasks and every later
root reused them through `migration_map` — no copy, no second container-18
row (the log shows the same row id each time; `fill_container_via_host`
re-PUTs identical values). The dashboard used to expect those tasks, notes and
files on every root and read "0 / 4". `shared_owner()` now drops them from the
expected side and the tasks cell shows "+N compart." linking to the owner.

**Every other root gets a pointer note — option 2, the manager's decision of
2026-11-20.** No copy of the task (that would count the invoice twelve times)
and no silence either: `apply_plan` step 4 detects a Faturamento whose map row
names another root as parent, reuses the task, skips its container row and
calls `write_shared_faturamento_note`, which writes one `Notepad` on THIS
project: "[Faturamento compartilhado] RDM n … migrado no projeto GLPI x (RDM
y), tarefa GLPI t". Marker `rdmshared:<faturamento id>` on its own first line,
scoped to the project like `rdmnote:`, so a re-run never doubles it.
`link_shared_faturamentos.py` (dry-run default, `--apply`) backfills the roots
migrated before that date through the same function; it reads each migrated
root's relations (one Redmine GET each) and confirms tracker 15 before writing,
because the map alone cannot tell a Faturamento from a related plain task.
`tests/test_shared_faturamento.py` pins both.

**The final page (2026-11-21) taught two more rules.** A shared
Faturamento's files are listed in every linked root's report but expected only
on its owner, so `explain_divergence` drops them from the pending side too -
48 roots read DIVERGE for that alone. And 404 files are **counted, not
listed**, in both the files table and the detail rows: ~15,900 of them pushed
the published page to 17 MB, past the 16 MB limit, and none needs a person.
`--pending-files` still writes every one.

**Hand-marked projects are separated, not counted.** Four production projects
(484, 945, 1041, 1043) carry a marker somebody typed in the GLPI UI.
`Row.foreign` is true when the project's name differs from the Redmine subject
**and** contains its own "RDM n" — both conditions, so neither an edited
subject nor a subject that cites another ticket flips one of ours. They leave
the progress bar and get their own table; the batch still treats them as
migrated. This is why `collect()` now always reads the root issue when it has
a Redmine client (`verify` only gates the full tree comparison) — which also
fixed the legend, which read 0 for every project without `--verify`.

The Lote view now defaults its limit to **500**, with a hint saying so. It is a
recommendation, not a ceiling: the server still accepts any number, and pinning
one in `serve.py` would make an operational choice unchangeable without a code
edit.

The **Configuração** tab is read-only and shows, since the same date, the
instance it is pointed at (hosts only), `entity_map.yml`, and the operational
constants — the entity default, the UTC offset, the document ceiling and the
255-character cut. Every one of those has moved at least once and none was
visible anywhere in the panel.

### The reporting contract

Reporting every skipped field is the primary functional requirement (spec 13,
rule 7), not an add-on. `Mapper` therefore never returns a bare payload — it
emits a `FieldRecord` with an `Outcome` (`WRITTEN`, `EMPTY_SOURCE`,
`NO_COUNTERPART`, `UNRESOLVED`, `NEVER_WRITE`) for every field it touched *and*
a sweep pass over every source custom field no mapping entry consumed. When
adding a code path that reads source data, add the corresponding records —
nothing may disappear silently. The same rule covers unreachable children,
cyclic trees, and ignored relations, which are all carried on `ProjectPlan`.

Attachments and notes obey the same rule through **parallel** mechanisms, not
the same one: `AttachmentOutcome` with report section 8, and `NoteOutcome` with
report section 9, each closing its own arithmetic. Both are deliberately absent
from `ProjectPlan.all_records()` — section 7 proves every source *field* landed
in exactly one bucket, and neither a file nor a note is a field. Folding either
in would break the one number the report exists to guarantee. The three sections
are independent proofs and must stay that way.

Watch the field name on `ProjectPlan`: `notes` is the apply-time message log
(`list[str]`, appended to the end of the report) and predates this phase. The
planned notes live on **`notes_planned`**.

**Section 7's arithmetic lives in exactly one place — `ProjectPlan.outcome_counts()`.**
The web panel's summary cards used to carry their own copy of the same loop, so
the cards and the text underneath them could have drifted apart, and only the
report's copy checked its own sum. Merged 2026-09-10; `test_summary.py` pins all
five numbers against the rendered report, not the three it pinned before. The
"count only known outcomes, compare against `len(records)`" shape is deliberate
and survives the merge: a record in no bucket makes the sum fail out loud, which
is how a `NEVER_WRITE` record that leaked into `all_records()` would announce
itself instead of quietly shrinking the total.

### Batch migration — `migrate_batch.py`

Opened 2026-08-27. Until this point the pipeline moved one issue at a time
(`python main.py --issue N`); 5627 in-scope roots remained. Design is in
`docs/superpowers/specs/2026-08-27-batch-migration-design.md`, which still
describes the two-phase shape this section no longer has.

**Phase 0 is gone. `purge_import.py` is retired and refuses to run.** Closed
decision 2026-09-10, taken by the manager after the audit of that day measured
what the tool would do against production. The tool was correct for the
instance it was written for and is dangerous here, which is the whole point:

- it was calibrated on the **test** instance, where 1253 of 1274 projects came
  from a 2026-06-06 bulk import that had written `rdmfield` misaligned — 698
  markers contradicting the RDM number in their own project's name, one marker
  sitting on 13 unrelated projects, 344 projects with no marker at all. That
  genuinely broke dedup in both directions, and phase 0 genuinely fixed it;
- **production is not that instance.** A dry-run there selected **1004
  projects** for `force_purge`, and **not one of them carries an `rdmfield`
  marker** — so there is no poisoned dedup here to repair. **236** of the 1004
  are not even named "RDM &lt;n&gt;" ("Manutenção Preventiva ENEL RJ -
  SUBESTAÇÕES - Ciclo 2024/2025"): ordinary customer projects that predate this
  tool;
- the safety net was calibrated too. `KEEP_PROJECT_IDS` holds ids 1286–1298,
  which **do not exist on production** — the highest project id is 1005 — so
  the `KeepListViolation` guard could never fire and the printed "Projetos
  preservados: 9" was reporting protection it was not providing.

The refusal is the first statement in `main()`, before the arguments are parsed
and before `load_settings`, because an instruction in a document is not a
control — this file used to present phase 0 as step one of the batch workflow.
The planning functions below it are deliberately left intact and still tested:
the selection rule, and the inverted deletion order (container row first,
project last, because a plugin container row outlives its host project), are
expensive evidence and the design doc refers to them. Nothing can reach the
network through them. See `tests/test_purge_disabled.py`.

**Dedup on production needs no repair, but it does need the markers to be
readable.** 789 of the 1028 projects are named "RDM &lt;n&gt;" and carry no
marker at all, which is invisible to `find_by_rdmfield` and therefore harmless
to a batch — those roots will simply be migrated, and the operator has to know
that the resulting project is a second GLPI project for that RDM number. That
is a business question about the pre-existing data, not a bug in this tool, and
it is the number report section 9 of the Progresso tab exists to keep visible.

**Phase 1, `migrate_batch.py`**, runs the actual migration in supervised,
resumable batches, one Redmine project at a time. Each item **is** the
existing `main.py` pipeline — `build_project_plan` then `apply_plan` inside a
`try`/`except` — so no migration logic is duplicated; everything already in
this file about entities, containers, notes, files, dates and truncation
keeps applying unchanged. The pending list comes from **one bulk read** of
every container-15 row rather than 5627 individual dedup searches — at that
scale the difference is minutes versus the better part of an hour before any
work even starts. Preflight, the entity-root widening and the dropdown cache
load all happen **once per batch run, not once per item**. A failing item
records its reason in the ledger and the run continues; stopping the whole
batch is reserved for a dead GLPI session or a failed preflight, where every
later item would fail identically anyway.

State lives in a new SQLite table, `batch_item`, deliberately **separate
from `migration_map`**: `migration_map` answers "what GLPI item does this
Redmine id map to", while `batch_item` answers "have we already tried this
root in this run, and what happened" — folding retry bookkeeping into the
mapping table would make a failed attempt look like a real mapping.
`--resume <run-id>` retries whatever the ledger still shows as pending or
failed. Each item writes its own report via the existing `Reporter`
(`reports/<run>/RDM<id>.txt`), and one `resumo.txt` sits above them with the
outcome counts and every failure's reason written out in full. `--purge-record`
still accepts a file and folds it in, but phase 0 is retired so nothing produces
one any more.

**A failed item writes its report too**, since 2026-09-10. It used to be written
only after the ledger was marked `ok`, which left the one item an operator
actually needs to read as the only one without a report. The rule is unchanged
where it matters: the write happens *after* the ledger in both branches and its
`OSError` is swallowed, because an `OSError` caught by the loop's broad `except`
would mark an item `failed` whose migration had already been committed to GLPI —
and `--resume` would then retry it and duplicate it. An item that failed while
*reading* has no plan to render and correctly leaves no file.

**The scale.** Redmine has exactly 4 projects. Three hold in-scope roots —
Área de Telecom **5451** (tracker 14), HYDRO **170** (tracker 42), Operação
CEMIG **6** (tracker 39) — for **5627** roots total. The fourth, "Configuração
REDE CORP VOIP", holds **zero issues of any tracker**; there is nothing there
to migrate, and it has no entry in `batch.selection.REDMINE_PROJECTS`.

## Hard rules (spec 13 — do not relax these)

1. **Match custom fields by name, never by id.** Ids differ per tracker: the
   spec's own "index 9" claim would have written a year into the billing field.
2. **Never auto-create a dropdown entry or an entity.** No match → skip the
   field + warn. Most dictionaries were populated on 2026-08-03, but a populated
   dictionary is not full coverage — an unmatched value is still skipped and
   reported, never invented. **One named exception since 2026-11-18:** the
   manager's rule that a `Tipo do Projeto` value outside GLPI's (rebuilt) list
   is written as **"Outro"**. It is a `fallback:` key on that single
   `mapping.yml` entry, not a default: the value is WRITTEN (section 7 is
   unchanged), the original rides in `FieldRecord.fallback_from`, the report
   lists it under "VALORES FORA DA LISTA DO GLPI", and `audit_coverage.py`
   shows it as `[→ Outro]` rather than lost. If "Outro" leaves the list, the
   field is UNRESOLVED again. Do not add a fallback to another field without
   an equally explicit business rule — `tests/test_dropdown_fallback.py`
   pins that Despesa still reports a miss.
3. **Never write to a field with `is_active: 0`** (declared under `never_write`
   in `mapping.yml`) — with one deliberate exception, `rdmfield`. Note the
   reason: verified in plugin source 1.24.3 that such a write is **not**
   rejected (`populateData()` has no `is_active` filter and a direct row write
   skips validation entirely); the value simply becomes invisible in the GLPI
   form. `rdmfield` flipped to `is_active: 0` and back to `1` during 2026-08-06;
   it is written either way because it is the dedup marker, and
   `searchText[rdmfield]` is unaffected by the flag — verified live against
   projects 1265/1266 while the field was inactive.
4. **Dry-run is the default.** No write without `--apply` *and* a confirmation
   shown after the full report.
5. **Tokens only from env/.env**, never in code, logs, or error text. Anything
   user-facing goes through `messages.redact()`; new secrets must be passed to
   `messages.register_secrets()`.
6. **Don't guess.** Anything not in the spec gets a `TODO` with a comment, or a
   question to the user — plus a dated verification comment when confirmed
   against the live API.
7. **The Redmine API is read-only.** No phase, in any of the three CLIs, ever
   writes to it — migration state lives in GLPI (`rdmfield`) and in the local
   SQLite ledger (`migration_map`, `batch_item`), never in the source. Closed
   decision 2026-08-27, and pinned by `tests/test_readonly_redmine.py`: it
   fails the moment `RedmineClient` grows a `.post(`/`.put(`/`.delete(`/
   `.patch(` call or a method named after one of those verbs.

## Language convention

User-facing text — CLI help, report body, error messages — is **PT-BR**, and
lives in `report/messages.py`. Code identifiers and comments are **English**;
migrated data (field names, values) is copied verbatim, never translated.

## Scope (closed decisions)

In scope as migration roots: trackers **14** (Projeto), **42** (Projeto
Hydro) and **39** (Projeto CEMIG). As tasks: 14, 42, **18** (Atividades),
**41** (Compras) and **40** (Subtarefa Cemig). Tracker
**15** (Faturamento) becomes a ProjectTask of type *Faturamento* on the **root**
project — never nested under its Redmine parent — carrying a container-26 row;
it is the only tracker that drives branching logic. Attachments left phase two
on 2026-08-10 and are now migrated as GLPI Documents; notes followed on
2026-08-11 as GLPI Notepad rows; CEMIG followed on 2026-08-19 — see all three
sections. An
out-of-scope child is not created in GLPI; it gets an explicit report line, and
its descendants are skipped too — its files and its notes are reported and left
behind with it. Scope lives in `config/settings.py`
(`IN_SCOPE_TASK_TRACKERS`, `IN_SCOPE_ROOT_TRACKERS`, `TRACKER_FATURAMENTO`,
`TRACKER_ATIVIDADES`, `TRACKER_COMPRAS`, `TRACKER_PROJETO_CEMIG`,
`TRACKER_SUBTAREFA_CEMIG`, `TRACKER_TO_PROJECTTASKTYPE`).

**The root's tracker is checked since 2026-08-19** — `root_tracker_rejection`
in [main.py](main.py), the last preflight step, riding on the Redmine
reachability GET that was already being made. Before that `IN_SCOPE_ROOT_TRACKERS`
was read by nothing but the web UI, so `--issue <anything>` built a plan for any
tracker at all: `_classify` returns PROJECT for the root **before** it looks at
the tracker, so a Faturamento or a dead tracker would quietly have become a
project. Scope only ever policed children. It is the last step on purpose — a
scope refusal must not mask a broken session or a missing right.

Task types come from `TRACKER_TO_PROJECTTASKTYPE` (15 → 3 Faturamento, 18 → 4
Atividade, 41 → 5 Compras, 40 → 6 Subtarefa Cemig). Trackers 14, 42 and 39
deliberately have no entry, so an untyped task is reported as `NO_COUNTERPART`
rather than as a lookup that failed.

### CEMIG — trackers 39 and 40, in scope since 2026-08-19

The exclusion had exactly one cause, spec 11.1: three of container 15's five
mandatory columns have **no source on tracker 39** — `Valor do Projeto`,
`Gestão` and `Responsável Cliente` do not exist on that tracker at all — so
`POST /Project` would be refused with `ERROR_GLPI_ADD "Alguns campos
obrigatórios estão vazios"`. Re-measured 2026-08-19 via `GET
/PluginFieldsField`: **all 25 fields of container 15 carry `mandatory: 0`**, the
same finding as the 2026-08-07 sweep. Proven the same day — RDM 19074 → project
1292 was written with all three columns empty.

**That single flag is the whole dependency.** Re-flag any of the five and
tracker 39 becomes unmigratable; the fix is GLPI-side, because the migration
cannot invent a value it has no source for. `MANDATORY_CONTAINER15_COLUMNS`
stays populated so the dry-run keeps naming the three every time — and this is
why `REPORT_SECTION_5_BLOCKING` is worded **conditionally**: that list is a
hard-coded guard, not a live read, and CEMIG is the first tracker where the
block ever fires. Claiming the project *will* be refused was a falsehood on all
six CEMIG projects.

Measured live 2026-08-19, and the numbers are small: tracker 39 has **6 issues,
every one of them parentless**, with no relations at all — hence no Faturamento
by either path. Tracker 40 has **49**, of which **35** hang off those six roots.
The other 14 are unreachable and knowingly left behind, exactly like the 16
orphan Compras: 8 have no parent, and 6 hang off issue **18575, which answers
HTTP 403 to the API token** — a project the token cannot see, not missing data.

Everything else was already in place and needed no code: statuses (15, 23, 14,
16) were all in `status_map.yml`; `Cliente` is `CEMIG D` / `CEMIG GT`, both
already in `entity_map.yml`; `Pendência` and `Tipo de Pendência` already had
`mapping.yml` entries and full dictionary coverage. Two GLPI-side rows were
added by hand: ProjectTaskType **6** `Subtarefa Cemig` (tracker 40 gets its own
type rather than borrowing Atividade, so 35 subtasks stay distinguishable from
tracker 18's 1259) and dictionary entry **30** `Gestão de Projeto` for `Tipo do
Projeto` — note that the pre-existing entry 25 is `Engenharia + Gestão de
Projeto`, a different value that exact-match comparison correctly refuses.
`user_map.yml` gained `gabriel.figueiredo` (RDM 192 → GLPI 306), the assignee of
three of the six.

**39 is a root tracker only, 40 a task tracker only**, and the asymmetry is
measured rather than assumed — no tracker-39 issue has a parent, so it never
appears as a child. `tests/test_scope_cemig.py` pins it, because "add CEMIG to
scope" reads like it means both sets.

Compras is a task tracker only, never a root. Of its 72 issues, 56 hang directly
off a tracker-14 or tracker-42 root and are migrated; the other **16 have no
parent at all** and are knowingly left unmigrated — nothing reaches them. Their
seven custom fields (`Cliente`, `Data Finalização`, `Data Cotação`, `Solicitação
Interna`, `Código Solicitação Interna`, `Data Aprovação FP&A`, `Pedido`) have no
column in `glpi_projecttasks` and go to the spec-9.4 comment dump, exactly as
Atividades do. All four statuses Compras uses were already in `status_map.yml`.

Container **16** (`camposadicionaistarefasdeprojeto`, type "dom" on ProjectTask)
is active but deliberately **not written**: three of its five fields are
`is_active: 0` and the dictionary behind the one real counterpart
(`tipodesitefield` ← "Tipo de Site") is empty, so every value would be skipped
anyway. Atividades keep the spec-9.4 comment dump. Because it is a "dom"
container, the moment any of its fields is flagged mandatory `POST /ProjectTask`
starts failing exactly as `POST /Project` did — the fix would be the same merge
`project_create_payload` does.

## Verified traps (real data, don't "simplify" these away)

- `include=children` returns only id/tracker/subject — each child needs its own
  GET. The `children` key may be absent entirely; always `.get("children", [])`.
  The same holds for `attachments`, which until 2026-08-10 was **not requested
  for descendants at all** (`_expand` used `include=("children",)` and
  `discover_from_relations` used `include=()`), so every child and every
  relation-sourced Faturamento looked like it had no files whatsoever.
- **`journals` has to be requested in all three of those places too**, and it is
  the same trap one level further: `DEFAULT_INCLUDE`, `_expand` and
  `discover_from_relations`. Miss any one and the root keeps its notes while
  every task and every relation-sourced Faturamento silently reads as having
  none. The proof it works is RDM 16467, whose notes land on the project (14),
  on the Compras task 19769 (2, descendant path) and on the Faturamento 17539
  (1, relation path) — one note on each of the three paths.
- **A multipart upload has to clear this client's own `Content-Type`.**
  `GlpiClient.__init__` sets `application/json` on the session, and `requests`
  only computes a multipart boundary when the header is absent — so
  `_upload()` passes `Content-Type: None` per request. Without it GLPI receives
  a body it cannot parse and reports an empty upload, which reads like a rights
  problem and is not one. This is why uploads bypass `_request()`.
- `searchText[comment]` finds a document marker, but it is the same substring
  match as everywhere else: `rdmattachment:2931` would match
  `rdmattachment:29314`. `_has_exact_marker` compares whole **lines**, which is
  why the marker is always written as the comment's first line on its own — and
  the read needs `full_range=True` for the same reason, because a filter that
  runs over a truncated page filters the wrong fifteen rows (fixed 2026-09-10;
  see the attachments section). The
  note marker repeats this exactly: `rdmnote:` on its own first line of
  `Notepad.content`, never folded into the readable author/date line — that line
  is rebuilt from Redmine on every run, and a marker that moved with it would
  stop matching and turn dedup into duplication.
- `notepad_rows` needs `range` for the same reason `document_links` does. It
  reads through the host sub-item route (`GET /Project/12/Notepad`), which
  scopes the answer by construction, so unlike the searchText helpers it has
  nothing to re-filter for exact equality afterwards.
- **A GLPI list GET returns only the first 15 rows without an explicit `range`.**
  Measured 2026-08-10: project 1277 has 19 linked documents and `document_links`
  read back 15. The four missing rows existed the whole time — the *reader* was
  truncated. That is why `_search` takes `full_range` (`SEARCH_FETCH_RANGE`);
  without it `_ensure_link` would post duplicates for anything past the 15th
  file on a re-run.
- GLPI refuses a duplicate `Document_Item`, so a re-run must check
  `document_links` before posting one — otherwise the refusal reads as a real
  failure. Deleting the GLPI project purges its links but **not** the documents;
  their markers survive, so a re-migration re-links them instead of re-uploading
  (55 MB, in the case of 17582).
- `glpi_documenttypes.ext` holds patterns in some rows, so a plain string miss
  can be a false alarm. An unknown extension is therefore a report **warning**
  and the upload is attempted anyway — GLPI stays the authority.
- Relation direction varies: the partner is the field that is **not** the
  current issue id (`relation_partner_id`). `relates` also links Projeto↔Projeto,
  so only tracker-15 partners may be migrated.
- Numeric values are copied verbatim after `.strip()`, never parsed:
  "Valor do Projeto" uses `66.977,45` while "Valor Total da NF" uses `5593.40`,
  and both target GLPI text columns.
- Dropdown comparison is `.strip()` + casefold — GLPI stores `MÉDIA`, Redmine
  sends `Média`. Dropdown itemtypes appear in two capitalisations
  (`...fielddropdown` / `...fieldDropdown`); `load_dropdown` falls back.
- GLPI `searchText` is a substring match, so `rdmfield=2023` would also match
  issue 20238 — results are always filtered for exact equality.
- Empty source values must be tested by falsiness, not `== ""`; real data has
  `null` where other issues have `""`.
- **`entities_id` used to be deliberately omitted; since 2026-08-12 it is always
  sent.** Verified 2026-07-30 that GLPI otherwise places the project in the
  session's active entity, which is why every project migrated before that date
  (1265–1283) sits in 75. Omitting the key is no longer safe: preflight now
  moves the session to the root entity, so a missing `entities_id` would file
  the project in entity 0 rather than in 75. See the entity section above.
- **A Document must be born in the entity of the item it will hang off.**
  Diagnosed 2026-08-12 on RDM 20438: the project went to entity 70 while the
  session sat at the root, so `POST /Document` filed all four documents in
  entity 0 with `is_recursive: 0` and every `POST /Document_Item` came back
  `ERROR_GLPI_ADD "Você não tem permissão para executar essa ação."` — four
  files uploaded, none linked, an empty Documentos tab. It reads exactly like
  the 2026-08-07 rights problem and is not one. `upload_document` therefore
  takes `entities_id` and `apply_attachments` passes the project's. Before
  entities existed this was impossible: session, project and document were all
  in 75.
- `status_map.yml` must cover the trackers actually in scope. It was written for
  Projeto only, so when tracker 15 became a task the three Faturamento statuses
  (19 `NF Emitida`, 21 `NF Paga`, 22 `NF Solicitada`) were missing and 3036 of
  3414 tasks — 88.9% — would have been created with no Estado. Check the map
  against real status counts whenever a tracker enters scope.
- `glpi_projectstates` contains duplicates: `Novo` at ids 1 and 12, and
  `NF solicitada` (14) next to `NF Solicitada` (17). The map targets 1 and 17;
  ids 12 and 14 should be merged away on the GLPI side.
- **Writing a container row needs UPDATE on the host itemtype's right, and a
  successful `GET /PluginFieldsField` does not prove it.** Diagnosed 2026-08-07:
  container-26 rows were refused with `ERROR_GLPI_ADD "Você não tem permissão
  para executar essa ação."` because the profile had `project` = 1151 but
  `projecttask` = 1145 — missing exactly UPDATE(2) and CREATE(4). Isolated by
  elimination: a payload with no data column at all is still refused (not the
  values), adding `entities_id: 75` changes nothing (not the entity), the same
  shape on container 25 with a `Project` host succeeds (not the code), and
  `PUT /ProjectTask/<id>` succeeds because GLPI honours "update my own tasks"
  there while the plugin wants the plain UPDATE bit. That last one is why the
  symptoms look self-contradictory. **RESOLVED the same day**: `projecttask` was
  raised to 1151 and a container-26 row now writes with its values.
  `can_write_projecttask_containers()` reads the bit from `GET /getActiveProfile`
  and preflight **warns** — never aborts, since only the Faturamento tab is lost.
- **Profile rights are not columns on `glpi_profiles`.** `GET /Profile/4` shows
  `projecttask` as a key, but `PUT /Profile/4` with `{"projecttask": 1151}`
  returns `{"4": true}` and changes **nothing** — a silent no-op that reads as
  success. Rights live in `glpi_profilerights`, one row per right: find it with
  `GET /Profile/<id>/ProfileRight` and `PUT /ProfileRight/<row id>` with
  `{"rights": <mask>}`. That is how the 2026-08-07 grant was applied (row 194).
- **A plugin `text` column is a VARCHAR(255), and going over it leaves an orphan
  project.** Diagnosed 2026-08-11 on RDM 17444, whose "Andamento do Projeto"
  holds 446 characters: `POST /Project` answered `ERROR_GLPI_ADD "MySQL query
  error: Data too long for column 'andamentodoprojetofield' (1406)"`. The trap
  is not the refusal, it is the order — **GLPI had already committed project
  1279** and only then did the plugin's add hook fail on its own INSERT. The
  project survived with no container row, hence no `rdmfield`, hence invisible
  to dedup: a retry would have created a second one. That is the exact opposite
  of the mandatory-field case above, where the plugin's *validation* refuses the
  project before anything is written. Do not conflate the two. A sweep of
  trackers 14 and 42 found **92 of 5589 issues** over the limit, worst 2788
  characters (RDM 2313). Closed decision 2026-08-11: `Mapper` truncates at
  `PLUGIN_TEXT_MAX_LENGTH` for `PLUGIN_CONTAINER_SECTIONS` only, sets
  `FieldRecord.truncated`, and the report grows a "CAMPOS CORTADOS" block
  showing both the kept and the dropped half. Core columns (`content`,
  `comment`) are TEXT and are never cut. The permanent fix is GLPI-side: change
  field 186 from the plugin's `text` type to `textarea`, which is backed by TEXT.
- **`Notepad` is absent from `CFG_GLPI['document_types']` and holds documents
  anyway.** That list (40 itemtypes on 2026-08-11, `Project` and `ProjectTask`
  among them) governs which itemtypes get a **Documentos tab** — not which can
  be the target of a `Document_Item`. Reading it as the latter is what produced
  the wrong conclusion that a note cannot carry a file. The authority is
  `Document_Item` itself: `POST` with `itemtype='Notepad'` was accepted over the
  API that day and GLPI filled `entities_id` (75) on its own.
- **`document_max_size` is not the real ceiling; PHP's `post_max_size` is, and
  the API does not expose it.** Diagnosed 2026-08-11 on RDM 17582's 33.5 MB
  `.eml`, refused with `ERROR_UPLOAD_FILE_TOO_BIG_POST_MAX_SIZE` even though
  `getGlpiConfig` reported `document_max_size = 50` (MB) on that instance and
  `DOCUMENT_MAX_SIZE_BYTES` let it through. GLPI checks its own ceiling first and
  only then hands the body to PHP, which applies the smaller limit — so the
  error surfaces at upload time and **never during the dry-run**. Nothing in
  `getGlpiConfig`, `/Config` or `/getGlpiConfig`'s other keys carries the PHP
  value; it is only observable by uploading.

  Measured bounds from that same run, both directions: the 11.3 MB `.docx` of
  RDM 17582 uploaded fine, the 33.5 MB `.eml` did not.

  **Narrowed 2026-08-31 by the first HYDRO batch, and it now matters.** RDM
  20550 carries four attachments: the 5.2 MB `.xlsx` and the 1.0 MB `.pdf`
  uploaded, while the **16.9 MB `.xlsx` and the 17.1 MB `.msg` both came back
  `ERROR_UPLOAD_FILE_TOO_BIG_POST_MAX_SIZE`**. Combined with the 11.3 MB
  success above, the effective ceiling sits **above 11.3 MB and below 16.9 MB**
  — which points squarely at `post_max_size = 16M`, since PHP counts the whole
  multipart body, not just the file.

  The exposure is no longer theoretical: 2 of the 52 attachments in a 20-project
  sample were refused, ~4%. Telecom is 5451 projects. Raise `php.ini` before
  that run rather than after, or those files are simply reported and left in
  Redmine.

  Raising it is a server-side change to `php.ini` — **both** `post_max_size` and
  `upload_max_filesize`, since `post_max_size` must stay the larger of the two.
  Do **not** lower `DOCUMENT_MAX_SIZE_BYTES` to match: that constant exists so a
  file GLPI itself would reject is skipped before anything is downloaded, and
  moving it to a guessed PHP value would start skipping files that upload
  perfectly well. The current behaviour is correct — attempt the upload, report
  the refusal as `FAILED_UPLOAD`, keep going.

  **Every Redmine read retries a dropped connection since 2026-11-19** — issue
  and tree reads too, not only downloads: Telecom batch 3 lost RDM 17525 whole
  to a `RemoteDisconnected` while the issue itself was being read, a path that
  had no retry. Manager's rule: the original attempt plus at most **3**
  retries (`REDMINE_RETRY_ATTEMPTS = 4`), pauses 5/15/30 s, one `[AVISO]` line
  printed per retry. `RedmineClient._with_retry` is the single loop for `_get`
  and `download_attachment`. The paragraph below describes the download-only
  first version (3 attempts, 2/5 s).

  **A dropped connection is retried since 2026-08-31; a 404 is not.**
  `download_attachment` makes up to `DOWNLOAD_RETRY_ATTEMPTS` (3) attempts with
  a growing pause, catching `requests.RequestException` only. The status-code
  branch raises `RedmineError` and is deliberately outside that catch: a 404
  means Redmine no longer has the file on disk — real data, seen on all 77 of
  RDM 1240's attachments — and three attempts at a missing file buy nothing but
  a slower run. Measured cause: the HYDRO batch lost RDM 19314's 48 KB
  attachment to `RemoteDisconnected`, and the same file downloaded first try
  minutes later; one drop in ~550 downloads, against Telecom's thirty-fold
  volume. Verified live that a real download still succeeds through the new
  path and that a 404 returns in 0.17 s, i.e. unretried.

  A large file has **two** independent failure points, and they look nothing
  alike. The same 33.5 MB attachment later failed on the Redmine side instead,
  with `RemoteDisconnected('Remote end closed connection without response')`
  during the download — reported as `FAILED_DOWNLOAD`. Read the outcome before
  blaming the GLPI limit.
- **An attachment can 404 while the Redmine host is perfectly fine.** RDM 1240's
  77 attachments (2016-2017) all answered 404 on `content_url` while RDM 16467's
  answered 200 from the same host in the same run — the old files are gone from
  Redmine's disk. This is data, not configuration: `--apply` degraded exactly as
  designed, reporting all 77 as `FAILED_DOWNLOAD` while the project, its tasks
  and its 37 notes were written. Do not go hunting for a broken `REDMINE_URL`.
- **The CLI used to blame the credentials for every failure of a run.**
  `main()` wrapped the whole session block in one `except ApiError` printing
  `PREFLIGHT_SESSION_FAILED`, which tells the operator to check `GLPI_URL`,
  `GLPI_USER_TOKEN` and `GLPI_APP_TOKEN`. So a refused `POST /Project` — the
  VARCHAR(255) case directly above, which leaves an orphan project — sent
  whoever was diagnosing it to three environment variables that had just
  carried a full preflight and a whole plan. Split 2026-09-10 on a
  `session_open` flag: before the session, the credentials message; after it,
  `CLI_RUN_FAILED`, which names the three causes actually measured here. The
  batch runner and the panel had always routed this correctly, so the symptom
  only appeared on `python main.py`.
- **A permission error can mean the parent is gone.** `POST /ProjectTask` with a
  `projects_id` that no longer exists fails with the same "Você não tem
  permissão" text as a real rights problem, and so does a container row whose
  host item was deleted. Confirm the parent still exists before blaming rights —
  on 2026-08-07 a deleted project sent this diagnosis down a false trail.
- **On production a "tab" container row is filled through its HOST item, never
  written directly.** Measured 2026-11-18. When a Project or ProjectTask is
  added, the plugin creates its container rows itself (empty, or filled from
  the POST input when the values ride in it — which is why container 23 comes
  out complete). A second `POST` on the container itemtype and a direct `PUT`
  on the row are **both refused** with "Você não tem permissão", even though
  Super-Admin holds right `4` on containers 18 and 23 — the highest value the
  plugin's profile screen stores (382 rows read: only 0, 1 and 4 exist), so
  there is no right to raise and inventing a `7` over the API would be a
  guess. What works is what the GLPI form does: `PUT /ProjectTask/<id>` (or
  `/Project/<id>`) with the container fields **plus `c_id`**. Proven on task
  14094: all 11 Faturamento values landed in the plugin's row 78, no second
  row, container 15 untouched. `fill_container_via_host` does this and reads
  the row back, because the PUT answers `{"id": true}` whatever the plugin did.
  The first Faturamento migrated on production (RDM 20438 → 1060) hit the old
  path and was repaired by hand this way.
- **A GLPI session expires during a long run, and the client renews it.**
  2026-11-21: the final dashboard scan of ~5,900 projects ran ten hours on one
  session; it expired, 1643 projects answered `401 ERROR_SESSION_TOKEN_INVALID`,
  and the closing read failed too, so nothing was saved. `_request` now renews
  once on that code and **re-applies `changeActiveEntities` before retrying** -
  the widening belongs to the session, and a renewed session without it would
  make every marker search blind to other entities, i.e. silent duplicates in
  a batch. `--workers N` splits the scan over N independent sessions, each
  widened, each with its own read-only SQLite connection. Test tokens must be
  long and unique: `init_session` registers them for `redact()`, and a token
  like "x" would be scrubbed from every later test's output.
- **A POST /Project can land while its answer is lost, and on container 23
  that project already carries the marker.** 2026-11-20, RDM 2443: the network
  dropped mid-POST, GLPI had created project 5630 with `rdmfieldtwo` (tab
  values ride in the POST input), the batch recorded a failure, and every later
  batch would have seen the marker and skipped the root - an empty shell
  forever. The opposite of the VARCHAR case above, where the project exists
  WITHOUT a marker. `apply_plan` step 1 now asks GLPI for the marker when the
  POST raises (`_recover_created_project`, 3 tries 10 s apart) and carries on
  with the project it finds. A shell that slips through anyway shows up on the
  dashboard as "sem mapa" (marker, no map row); `retry_files.py --complete`
  records it in the map and runs the full `apply_plan` on it.
- **The plugin stopped pre-creating "tab" rows on 2026-11-20, and the host
  PUT creates them.** Every ProjectTask up to 17084 (end of batch 7's night
  run) got an empty container-18 row from the plugin; every task after it -
  ours and 60 "Etapa" tasks another user created that morning - got none.
  `create_faturamento_row` then fell through to the direct POST, which
  production refuses, and all 61 Faturamentos of the resumed batch 7 were
  created with an empty Faturamento tab. The same `PUT /ProjectTask/<id>` with
  `c_id` that fills an existing row also CREATES a missing one (task 17147 ->
  row 3069, all 11 values read back), so it is now tried first whatever the
  row state; the POST is only the fallback when that PUT lands nothing.
  `repair_faturamento_rows.py` filled the 61 afterwards, and the dashboard
  drops a refused-row warning once the row is in `migration_map`. Cause on
  the GLPI side unknown - nothing in the container's own record changed.
- **`_search(full_range=True)` pins `range` to `"0-999"` — a ceiling, not a page
  loop.** GLPI already held 930 container-15 rows on 2026-08-27, close enough
  that one more import would have truncated the read in silence, and a
  truncated read here does not raise: it just makes the batch believe the rows
  past the cap were never migrated and migrate them a second time.
  `GlpiClient.iter_all_rows()` pages properly instead, and advances its cursor
  by rows **received**, not rows requested, so a server that ignores `range`
  cannot spin it forever.

## Open points before production (spec 11)

Two things gate a full Telecom run, and neither is in this repository:

1. **`post_max_size` in `php.ini`.** Measured ~16 MB on the test instance;
   production's `document_max_size` reads **25 MB** since 2026-11-12
   (`DOCUMENT_MAX_SIZE_MB` follows it), its PHP limit is still unmeasured.
   ~4% of attachments in a 20-project sample were refused.
   Telecom is 5451 roots. Files over the limit are reported as `FAILED_UPLOAD`
   and left in Redmine, so this costs data silently unless the report is read.
2. **789 production projects named "RDM &lt;n&gt;" carry no marker.** They are
   invisible to dedup, so a batch will migrate those roots again and the
   instance ends up with two projects per RDM number. That is a decision about
   pre-existing data, not a defect here — but it has to be taken before the run,
   not after. The Progresso tab reports the number in its own tile.

Five project-container columns are listed in `MANDATORY_CONTAINER15_COLUMNS`; while
GLPI has them flagged, missing ones **refuse the project**, and the dry-run
report surfaces them. Tracker 14 covers all five. **Tracker 39 covers two** —
it has no `Valor do Projeto`, `Gestão` or `Responsável Cliente` at all — which
was the sole reason CEMIG stayed out of scope until 2026-08-19. It is in scope
now because the live flags read `mandatory: 0`, not because the data appeared:
the six CEMIG projects are written with those three columns empty. See the CEMIG
section under Scope; this is the one open point that would close the tracker
again if an admin re-flagged it.

`MANDATORY_CONTAINER26_COLUMNS` is **empty since 2026-08-07**: a sweep of
`GET /PluginFieldsField` found `mandatory: 0` on every field of the Faturamento
container —
including field 225 ("Status Faturamento"), whose unflagging was the standing
GLPI-side request. Report section 5 no longer lists it. Field 225 stays in
`never_write` for the reason that has not changed: the task's core **Estado**
already carries the same status.

The same sweep found the project container's five columns at `mandatory: 0` as
well, yet `MANDATORY_CONTAINER15_COLUMNS` is deliberately left populated — a
flag there *refuses the project*, the flags have flipped before, and the tuple
only costs a report line. Re-measured on production 2026-09-03: all 22 fields
of container 17 read `is_active: 1, mandatory: 0`, and all 16 of container 18
likewise.

### Faturamento stays on container 26 — CLOSED, confirmed with the manager 2026-08-07

A Faturamento is a ProjectTask of type *Faturamento* whose invoice data lives on
its **Faturamento tab** (container 26). This is a product decision, not a
technical one; do not re-open it on technical grounds.

**Therefore the `projecttask` UPDATE right is a hard prerequisite, not a
workaround.** It was granted on 2026-08-07 (profile 4 Super-Admin, `projecttask`
1145 → 1151) and verified end to end: a container-26 row created on a ProjectTask
with its values stored. Should it ever be revoked, every Faturamento is created
as an empty shell — name, Estado and Tipo, with none of the invoice values.
Preflight warns (`PREFLIGHT_PROJECTTASK_RIGHT_MISSING`); it does not abort,
because a project with no Faturamento is unaffected.

**Rejected alternative, kept because the evidence is expensive to re-derive.**
Moving the invoice fields into container 16 (the "dom" container on ProjectTask)
*would* sidestep the missing right: a "dom" container's values ride inside the
`POST /ProjectTask` input and the plugin writes the row from GLPI's own add
hook, which never reaches the REST rights check. Proven live on 2026-08-07 —
`POST /ProjectTask` carrying `plugin_fields_prioridadefielddropdowns_id: 7`
produced container-16 row 5883 with that value, in entity 75, while the profile
still lacked the right; the throwaway task was purged afterwards. It was dropped
because the manager confirmed the tab is what the business wants, and because it
carried two real costs: there is **no repair path** (`PUT` on a ProjectTask
container row is refused too, so everything must land in one `POST`, with no
equivalent of `write_additional_fields_row`'s update branch), and container 16
is **shared by every ProjectTask**, so one field flagged mandatory would break
`POST /ProjectTask` for Atividades and Compras as well.

Do not confuse the two fields. **Estado** on a ProjectTask is core GLPI
(`glpi_projectstates`); **Status Faturamento** is a plugin dropdown shown on the
task's *Faturamento* tab. They look interchangeable in the UI and are not.

Watch the column spelling too: a plugin dropdown field named `x` stores into
`plugin_fields_xdropdowns_id`, while every other field type keeps the bare name.

**Tasks have no dedup marker.** Container 15 has `rdmfield`; containers 16 and
26 have no equivalent (container 16's table holds an orphan `idrdmfieldtwo`
column with no field definition behind it). Re-running therefore relies on the
local SQLite map alone for tasks, which is a crash guard, not an authority —
the biggest exposure now that 1259 Atividades and 3414 Faturamentos are in
scope. The fix is a GLPI-side request: add an `rdmfield` text field to container
16.

`responsvelprojetofield` needs **two** fixes before it can be mapped:
`is_active: 1` **and** a populated `PluginFieldsResponsvelprojetofielddropdown`
(0 entries on 2026-08-06). Activating the field alone changes nothing under
rule 2.

Also undecided: `plan_end_date` source (currently `DATA TERMINO PLANEJADA` →
fallback `due_date`) and `real_end_date` (currently `Data Finalização` only;
`closed_on` is reported, never written).

**The instance keeps moving.** Container 25 read `is_active: 0` and `1` within
the same day; the mandatory flags and the deactivation of fields 92/93/94 all
landed after `mapping.yml` was last verified. Re-run `python audit_coverage.py`
before a production run rather than trusting the dated comments in
`mapping.yml`.
