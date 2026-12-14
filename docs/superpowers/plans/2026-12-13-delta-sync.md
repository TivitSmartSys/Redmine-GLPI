# Delta Sync (Redmine → GLPI after the migration) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `sync_delta.py` migrates the roots created in Redmine after the migration and brings every already-migrated project whose Redmine tree changed up to date, recording each change in SQLite for a later dashboard.

**Architecture:** A new `sync/` package. `selection` finds changed roots via Redmine `updated_on` against a per-root watermark. `diff` (pure) turns a `MappingResult` into the expected column values and compares them with what GLPI holds. `update` PUTs only the differences, then calls the unchanged `apply_plan` to create what is new. `store` keeps three new tables (`sync_run`, `sync_root`, `sync_change`). New roots reuse `pending_roots` + `run_batch` untouched.

**Tech Stack:** Python 3, requests, SQLite, pytest — same as the repo. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-13-delta-sync-design.md`

## Global Constraints

- Redmine is read-only: only GETs, never `.post/.put/.delete/.patch` on `RedmineClient` (`tests/test_readonly_redmine.py`).
- Dry-run is the default; writes need `--apply` **and** "sim" (or `--yes`) shown after the plan.
- Nothing is ever deleted in GLPI. Anything gone from Redmine is `removed_in_redmine`, reported only.
- `date_creation` is never re-sent. `entities_id` is never re-sent; a different entity is recorded as `entity_not_applied`.
- A value Redmine has but GLPI cannot resolve (`Outcome.UNRESOLVED`) leaves GLPI untouched → `field_unresolved`. A value Redmine no longer has (`Outcome.EMPTY_SOURCE`) is cleared in GLPI → `field_cleared`.
- A shared Faturamento's task and its tab row are updated only from its owner root (`migration_map.parent_redmine_id == root`).
- Container rows are written only through `GlpiClient.fill_container_via_host` (direct row writes are refused on production).
- User-facing text is PT-BR, lives in `report/messages.py`. Identifiers and comments are English.
- Tokens are never printed; every user-facing error goes through `messages.redact()`.
- `migration_map.redmine_id` also holds attachment and journal ids: every query on it that means "an issue" filters `glpi_itemtype IN ('Project','ProjectTask')`.
- Watermark: `migrated_at` is local time UTC−3 → `MIGRATION_MAP_CLOCK_UTC_OFFSET_HOURS = -3`; safety margin `SYNC_WATERMARK_MARGIN_HOURS = 6`. `synced_at` is stored as UTC `YYYY-MM-DDTHH:MM:SSZ`.

## Review Focus

- A root with no Redmine change must produce **zero** `field_*` rows. Most likely break: dates (`2026-11-02` vs `2026-11-02 00:00:00`), HTML-escaped `content` (`&lt;`), `0`/`None`/`""` on id columns, int vs `"40"`. → Task 2, `test_idle_values_produce_no_diff`.
- A GLPI item that no longer exists (project purged or in the trash, task deleted by hand) must skip that root (or that task) with a reason, not crash the run. → Task 5, `test_missing_glpi_project_skips_root` and `test_deleted_task_is_reported_not_recreated`.
- A PUT that GLPI answers `true` but does not apply must not be recorded as done. → Task 5, `test_put_without_effect_is_recorded_as_failed`.
- A dry-run must not move the watermark, and a failed root must not move it. → Task 1, `test_watermark_ignores_dry_run_and_failed`.
- The same Redmine issue reaching a root by two paths (child and relation), or one changed issue mapping to the root twice, must queue the root once. → Task 4, `test_root_is_queued_once`.

---

### Task 1: Settings and the sync ledger

**Files:**
- Modify: `config/settings.py` (next to `REDMINE_TO_GLPI_UTC_OFFSET_HOURS`)
- Create: `sync/__init__.py`, `sync/store.py`
- Test: `tests/test_sync_store.py`

**Interfaces:**
- Produces:
  - `MIGRATION_MAP_CLOCK_UTC_OFFSET_HOURS = -3`, `SYNC_WATERMARK_MARGIN_HOURS = 6` in `config/settings.py`.
  - `@dataclass Change(root_id: int, redmine_id: int, glpi_itemtype: str, glpi_id: int | None, kind: str, field_label: str = "", column: str = "", old_value: str = "", new_value: str = "", old_display: str = "", new_display: str = "")` in `sync/store.py`.
  - `CHANGE_KINDS = ("field_changed", "field_cleared", "field_unresolved", "task_created", "faturamento_created", "note_added", "file_added", "file_failed", "project_created", "removed_in_redmine", "entity_not_applied", "update_failed")`.
  - `class SyncStore(path)`, context manager, same SQLite file as `MigrationStore`:
    - `start_run(mode: str) -> str` (`mode` in `"dry-run" | "apply"`; run id `YYYYMMDD-HHMMSS-<6 hex>` like `BatchLedger`)
    - `finish_run(run_id: str) -> None`
    - `record_root(run_id, root_id: int, glpi_project_id: int | None, state: str, detail: str = "", synced_at: str | None = None) -> None` (`state` in `updated | unchanged | new | skipped | failed`)
    - `record_changes(run_id: str, changes: list[Change]) -> None`
    - `last_synced(root_id: int) -> str | None` — max `synced_at` over rows of `apply` runs with state `updated | unchanged`
    - `changes(run_id: str) -> list[Change]`, `roots(run_id: str) -> list[dict]`
  - `watermark(root_id: int, sync_store: SyncStore, migration_store: MigrationStore) -> str | None` in `sync/store.py`: `last_synced` if any, else the `Project` row's `migrated_at` + 3 h (to UTC); minus `SYNC_WATERMARK_MARGIN_HOURS` in both cases; `None` when the root is not in the map. Returns UTC `YYYY-MM-DDTHH:MM:SSZ`.

- [ ] **Step 1: Write the failing tests**

```python
def test_tables_are_created_beside_migration_map(tmp_path): ...  # sync_run, sync_root, sync_change exist; migration_map untouched
def test_changes_round_trip(tmp_path):
    with SyncStore(tmp_path / "m.db") as s:
        run = s.start_run("apply")
        s.record_changes(run, [Change(20438, 20438, "Project", 1060, "field_changed",
                                      "Estado", "projectstates_id", "3", "5", "Em andamento", "Concluído")])
        assert s.changes(run)[0].new_display == "Concluído"
def test_watermark_from_migrated_at(tmp_path):
    # Project row migrated_at 2026-11-20T10:00:00 (local UTC-3) -> 13:00Z, minus 6 h margin
    assert watermark(20438, sync, mig) == "2026-11-20T07:00:00Z"
def test_watermark_prefers_last_apply_sync(tmp_path):
    # record_root(apply run, 20438, state="updated", synced_at="2026-12-13T12:00:00Z")
    assert watermark(20438, sync, mig) == "2026-12-13T06:00:00Z"
def test_watermark_ignores_dry_run_and_failed(tmp_path): ...  # dry-run "updated" and apply "failed" rows do not count
def test_watermark_none_for_unmapped_root(tmp_path): ...
```

- [ ] **Step 2: Run and see them fail** — `python -m pytest tests/test_sync_store.py -q` → FAIL, `ModuleNotFoundError: sync`.
- [ ] **Step 3: Implement** `sync/store.py` and the two constants. `CREATE TABLE IF NOT EXISTS`; one connection; `_now_utc()` helper.
- [ ] **Step 4: Run** `python -m pytest tests/test_sync_store.py -q` → PASS.
- [ ] **Step 5: Commit** `git add config/settings.py sync/ tests/test_sync_store.py && git commit -m "feat(sync): ledger tables and per-root watermark"`

---

### Task 2: Pure diff — expected values and normalised comparison

**Files:**
- Create: `sync/diff.py`
- Test: `tests/test_sync_diff.py`

**Interfaces:**
- Consumes: `transform.mapper.MappingResult`, `FieldRecord`, `Outcome`.
- Produces:
  - `column_transforms(mapping: dict, section: str) -> dict[str, str]` — column → transform (`text`, `longtext`, `date`, `datetime`, `integer`, `yesno`, `status`, `user`, `tasktype`, `dropdown`), from the `mapping.yml` section.
  - `EXCLUDED_COLUMNS = frozenset({"date_creation", "entities_id"})`.
  - `@dataclass Expected(values: dict[str, Any], cleared: set[str], unresolved: list[FieldRecord])`.
  - `expected_values(result: MappingResult, transforms: dict[str, str], extra_columns: dict[str, Any] | None = None) -> Expected`:
    - every `WRITTEN` record → `values[col] = written_value`;
    - every `EMPTY_SOURCE` record with a `target_column` in `transforms` → `values[col] = cleared_value(transform)` and `col in cleared`;
    - `UNRESOLVED` → `unresolved`, column absent from `values`;
    - `NO_COUNTERPART`/`NEVER_WRITE` → ignored;
    - columns in `EXCLUDED_COLUMNS` never appear in `values`;
    - `extra_columns` is merged as-is (used for the task `comment` dump and `projecttasks_id`).
  - `cleared_value(transform: str) -> Any`: `text`/`longtext` → `""`; `date`/`datetime` → `None`; `integer` → `0`; `status`/`user`/`tasktype`/`dropdown`/`yesno` → `0`.
  - `normalise(value: Any, transform: str) -> str`:
    - `date` → first 10 chars;
    - `datetime` → first 19 chars;
    - `integer`/id transforms → `str(int(float(v)))`, with `None`/`""`/`0` → `"0"`;
    - text → `html.unescape(str(v)).replace("\r\n", "\n").strip()`;
    - `None` → `""` for text and dates.
  - `@dataclass FieldDiff(column: str, old: Any, new: Any, cleared: bool)`.
  - `diff_values(current: dict, expected: Expected, transforms: dict[str, str]) -> list[FieldDiff]` — only the columns whose normalised values differ; a column missing from `current` counts as `None`.

- [ ] **Step 1: Write the failing tests**

```python
T = {"name": "text", "content": "text", "projectstates_id": "status", "users_id": "user",
     "plan_start_date": "date", "percent_done": "integer", "plugin_fields_gestofielddropdowns_id": "dropdown"}

def test_idle_values_produce_no_diff():
    current = {"name": "A & B", "content": "x &lt;y&gt;\r\n", "projectstates_id": 3, "users_id": 0,
               "plan_start_date": "2026-11-02 00:00:00", "percent_done": "40",
               "plugin_fields_gestofielddropdowns_id": None}
    exp = Expected(values={"name": "A & B", "content": "x <y>", "projectstates_id": 3, "users_id": 0,
                           "plan_start_date": "2026-11-02", "percent_done": 40,
                           "plugin_fields_gestofielddropdowns_id": 0}, cleared=set(), unresolved=[])
    assert diff_values(current, exp, T) == []

def test_changed_status_is_one_diff():
    d = diff_values({"projectstates_id": 3}, Expected({"projectstates_id": 5}, set(), []), T)
    assert d == [FieldDiff("projectstates_id", 3, 5, False)]

def test_empty_source_clears_and_unresolved_is_left_alone():
    r = MappingResult(payload={}, records=[
        FieldRecord("NOTAS", Outcome.EMPTY_SOURCE, target_column="comment"),
        FieldRecord("issue.assigned_to.id", Outcome.UNRESOLVED, raw_value="77", target_column="users_id")])
    e = expected_values(r, {"comment": "text", "users_id": "user"})
    assert e.values == {"comment": ""} and e.cleared == {"comment"} and [x.target_column for x in e.unresolved] == ["users_id"]

def test_date_creation_and_entity_never_expected(): ...  # WRITTEN records for both -> absent from values
def test_column_transforms_reads_mapping_section(): ...  # project_core: name->text, projectstates_id->status, plan_end_date->date
```

- [ ] **Step 2: Run and see them fail** — `python -m pytest tests/test_sync_diff.py -q` → FAIL.
- [ ] **Step 3: Implement** `sync/diff.py`. Pure: no client, no I/O.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git commit -m "feat(sync): pure normalised diff of mapped vs GLPI values"`

---

### Task 3: Readable names for the change log

**Files:**
- Create: `sync/display.py`
- Modify: `report/messages.py` (add `SYNC_COLUMN_LABELS`)
- Test: `tests/test_sync_display.py`

**Interfaces:**
- Produces:
  - `SYNC_COLUMN_LABELS: dict[str, str]` in `report/messages.py`, PT-BR labels for core columns:
    - `name` "Nome", `content` "Descrição", `projectstates_id` "Estado", `users_id` "Responsável";
    - `plan_start_date` "Início planejado", `plan_end_date` "Término planejado", `real_end_date` "Término real";
    - `percent_done` "% concluído", `comment` "Comentário", `projecttasktypes_id` "Tipo de tarefa", `projecttasks_id` "Tarefa-pai".
  - `class DisplayResolver(glpi)`: `display(transform: str, column: str, value: Any, itemtype: str | None = None) -> str`.
    - Id transforms are resolved through `glpi.get_item(itemtype, id)["name"]` (`completename` when present for `User`: use `realname firstname` if set, else `name`), memoised per `(itemtype, id)`. Itemtypes: `status` → `ProjectState`, `user` → `User`, `tasktype` → `ProjectTaskType`, `dropdown` → the mapping entry's `itemtype`, `projecttasks_id` → `ProjectTask`.
    - `0`/`None`/`""` → `"(vazio)"`. `yesno` → `"Sim"`/`"Não"`.
    - Text longer than 200 chars → first 200 + `"…"`.
    - A failed lookup → `"#<id>"`, never raises.
  - `field_label(column: str, record_label: str) -> str`: `SYNC_COLUMN_LABELS` if the column is there, else the Redmine label (`FieldRecord.source_label`, a custom-field name).

- [ ] **Step 1: Write the failing tests** — a fake glpi with `get_item` counting calls:
  - `test_status_id_becomes_name`;
  - `test_lookup_is_memoised` (2 calls → 1 GET);
  - `test_missing_item_shows_hash_id`;
  - `test_empty_is_vazio`;
  - `test_long_text_is_cut`;
  - `test_label_prefers_pt_br_core_label` (`field_label("projectstates_id", "issue.status.id") == "Estado"`; `field_label("valordoprojetofieldtwo", "Valor do Projeto") == "Valor do Projeto"`).
- [ ] **Step 2: Run** `python -m pytest tests/test_sync_display.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git commit -m "feat(sync): readable names for changed values"`

---

### Task 4: Which roots changed

**Files:**
- Create: `sync/selection.py`
- Modify: `clients/redmine.py` — `iter_issues` gains an optional `updated_since: str | None = None`, sent as `updated_on=">=<value>"`. Still a GET.
- Test: `tests/test_sync_selection.py`

**Interfaces:**
- Consumes: `watermark()` (Task 1), `MigrationStore`, `RedmineClient.iter_issues`, `RedmineClient.fetch_issue(id, include=())`, `batch.selection.REDMINE_PROJECTS`.
- Produces:
  - `issue_parents(migration_store) -> tuple[dict[int, int | None], set[int]]` — `(redmine_id → parent_redmine_id for ProjectTask rows, set of Project root ids)`, filtered to `glpi_itemtype IN ('Project','ProjectTask')`.
  - `root_of(issue_id: int, parents: dict, roots: set[int]) -> int | None` — walks `parents` up to a member of `roots`; stops on a cycle; `None` when the chain leaves the map.
  - `@dataclass ChangedRoots(roots: dict[int, list[int]], unreachable: list[int])` — root → the changed issue ids that led to it; `unreachable` = changed issues with no path to a migrated root and not themselves a candidate root (orphan Atividades/Faturamentos).
  - `changed_roots(redmine, migration_store, sync_store, project_id: str) -> ChangedRoots`.
    - `cutoff` = the minimum `watermark()` over every root in the map.
    - One paged `iter_issues(tracker_id=None, project_id=project_id, updated_since=cutoff)`. `tracker_id` becomes optional in `iter_issues` (omit the param when `None`).
    - For each issue, find its root:
      - in the map → `root_of`;
      - not in the map but has `parent` → walk `parent.id` (from the page, else `fetch_issue(id, include=())`) until an issue in the map;
      - parentless and unmapped → skip, since phase 1 handles new roots, and record it as `unreachable` unless its tracker is the project's root tracker.
    - Keep `(root, issue)` only when `issue["updated_on"] > watermark(root)`.

- [ ] **Step 1: Write the failing tests** with a fake Redmine yielding dicts `{"id", "tracker": {"id"}, "parent": {"id"}?, "updated_on"}` and a real `MigrationStore`/`SyncStore` in `tmp_path`:
  - `test_changed_task_reaches_its_root` (task 2 → task 1 → root 10 via map);
  - `test_new_child_of_migrated_task_reaches_root` (unmapped 99 with parent 2);
  - `test_change_before_watermark_is_ignored`;
  - `test_root_is_queued_once` (root and two of its tasks changed → `roots == {10: [10, 2, 3]}`);
  - `test_orphan_faturamento_is_unreachable`;
  - `test_new_root_is_left_to_phase_one` (parentless, root tracker, unmapped → neither in `roots` nor `unreachable`);
  - `test_attachment_id_colliding_with_issue_id_is_not_a_root` (map has `Document` row `redmine_id=21004`; issue 21004 is a new root → not in `roots`).
- [ ] **Step 2: Run** `python -m pytest tests/test_sync_selection.py tests/test_readonly_redmine.py -q` → the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same command → all PASS (`test_readonly_redmine` still green).
- [ ] **Step 5: Commit** `git commit -m "feat(sync): select roots whose Redmine tree changed after their watermark"`

---

### Task 5: Update one root

**Files:**
- Create: `sync/update.py`
- Modify: `clients/glpi.py` — add `update_item(itemtype: str, item_id: int, values: dict) -> None` (`PUT /<itemtype>/<id>` with `{"input": {"id": id, **values}}`).
- Test: `tests/test_sync_update.py`

**Interfaces:**
- Consumes:
  - Tasks 1–3;
  - `main.build_project_plan`, `main.apply_plan`;
  - `retry_files.fill_ids` (moved to `sync/update.py` and re-imported by `retry_files.py` so there is one copy);
  - `GlpiClient.get_item`, `get_container_rows`, `fill_container_via_host`, `update_item`;
  - settings `CONTAINER_ID_ADDITIONAL_FIELDS`, `ITEMTYPE_ADDITIONAL_FIELDS`, `CONTAINER_ID_FATURAMENTO`, `ITEMTYPE_FATURAMENTO`.
- Produces:
  - `@dataclass RootResult(root_id: int, glpi_project_id: int | None, state: str, detail: str, changes: list[Change], plan: ProjectPlan | None, synced_at: str)`.
  - `update_root(glpi, redmine, mapping: dict, migration_store, display: DisplayResolver, root_id: int, *, apply_mode: bool) -> RootResult`.

Order inside `update_root`. Every diff is computed in both modes; only `apply_mode` writes.

1. `synced_at` = now (UTC) **before** reading Redmine.
2. `project_id = migration_store.lookup(root_id, "Project").glpi_id`. Then `glpi.get_item("Project", project_id)`:
   - `None` or `is_deleted == 1` → state `skipped`, with the detail from messages;
   - otherwise keep the item as `current_project`.
3. Build the plan with `build_project_plan`, then `fill_ids`. Each issue id `fill_ids` returns is a **new** task, left to `apply_plan`.
4. **Project core:**
   - `expected_values(plan.core, column_transforms(mapping, "project_core"))`, then diff against `current_project`;
   - if `plan.core.payload` has an `entities_id` different from the project's `entities_id`, record one `entity_not_applied`.
5. **Project container:** expected from `plan.container15` / `"container15"`. Current is `get_container_rows(ITEMTYPE_ADDITIONAL_FIELDS, project_id)[0]` (empty dict if no row). Write the diff with `fill_container_via_host("Project", project_id, CONTAINER_ID_ADDITIONAL_FIELDS, ITEMTYPE_ADDITIONAL_FIELDS, {col: new})`.
6. **Each existing task:**
   - `get_item("ProjectTask", id)`; if `None`, record `update_failed` with detail "tarefa não existe mais no GLPI" and **do not recreate** it;
   - expected from `task.result` / `"task_core"`, plus `extra_columns`:
     - `comment` = `payload.get("comment", "")`;
     - `projecttasks_id` = the parent's GLPI id, or `0` when the parent is the root.
7. **Each existing Faturamento owned by this root:** core diff as in step 6 (no `projecttasks_id`, always `0`), and the tab diff via `fill_container_via_host("ProjectTask", task_id, CONTAINER_ID_FATURAMENTO, ITEMTYPE_FATURAMENTO, …)`. A Faturamento owned by another root is not touched.
8. **Core diffs:** `update_item(itemtype, id, {col: new …})`, then `get_item` again and re-diff. A column still different → `update_failed` (detail names the columns), not `field_changed`.
9. **Each diff:**
   - becomes a `Change` with `kind="field_cleared"` when `diff.cleared`, else `"field_changed"`;
   - `old_display`/`new_display` come from `DisplayResolver`; `field_label` from `field_label()`;
   - `old_value`/`new_value` hold `str()` of the raw values;
   - each `Expected.unresolved` record → `field_unresolved` with `new_display = record.raw_value` and `old_display` = GLPI's current value shown.
10. **Removed in Redmine:**
    - every `ProjectTask` row in the map whose parent chain reaches `root_id` but which is absent from `plan.tasks + plan.faturamento` → `removed_in_redmine` (no write);
    - every `Document` row with `parent_redmine_id` in the tree whose attachment id is absent from `plan.attachments` → `removed_in_redmine`.
11. **Apply mode only:**
    - snapshot `migration_store.entries_for_root(root_id)` ids;
    - call `apply_plan(glpi, plan, migration_store, redmine=redmine)`;
    - new `ProjectTask` map rows → `task_created` or `faturamento_created` (tracker 15);
    - notes with outcome `WRITTEN` → `note_added`;
    - attachments uploaded → `file_added`; attachments `FAILED_*`/`TOO_BIG` → `file_failed`.
12. **Dry-run:**
    - new tasks/Faturamentos from step 3 → `task_created`/`faturamento_created` with `glpi_id=None`;
    - planned notes and files not yet in the map → `note_added`/`file_added` with `glpi_id=None`. In the dry-run this is "não está no mapa"; GLPI dedup decides at apply time.
13. **State:**
    - `failed` when an `ApiError` escapes; detail is `messages.redact(exc)`; the changes gathered so far are kept;
    - `updated` when any change has a kind other than `field_unresolved`/`removed_in_redmine`/`entity_not_applied`;
    - `unchanged` otherwise.

- [ ] **Step 1: Write the failing tests.** Fake glpi records every PUT; fake plan built with `tests.test_apply_project_dedup.minimal_plan`; `apply_plan` monkeypatched where creation is not the subject.
  - `test_status_change_puts_only_that_column` — `update_item` called with `{"projectstates_id": 5}` exactly.
  - `test_idle_root_writes_nothing_and_is_unchanged`.
  - `test_dry_run_writes_nothing_but_records_changes` — no PUT, `apply_plan` not called, changes present.
  - `test_missing_glpi_project_skips_root` — `get_item` → None → state `skipped`, no PUT.
  - `test_deleted_task_is_reported_not_recreated` — task in map, `get_item` None → `update_failed`, `create_project_task` never called.
  - `test_put_without_effect_is_recorded_as_failed` — re-read still old → `update_failed`, no `field_changed`.
  - `test_shared_faturamento_untouched_from_non_owner` — map parent of the Faturamento is another root → no PUT on that task.
  - `test_container_diff_goes_through_host` — `fill_container_via_host` called with only the differing column.
  - `test_entity_difference_is_reported_not_written`.
  - `test_task_removed_in_redmine_is_reported_not_deleted` — `delete_item` never called.
  - `test_new_task_recorded_after_apply` — `apply_plan` stub records a new map row → one `task_created`.
- [ ] **Step 2: Run** `python -m pytest tests/test_sync_update.py -q` → FAIL.
- [ ] **Step 3: Implement** `sync/update.py` and `GlpiClient.update_item`. Move `fill_ids` from `retry_files.py` into `sync/update.py` and import it back in `retry_files.py`.
- [ ] **Step 4: Run** `python -m pytest tests/test_sync_update.py tests/test_retry_files.py -q` → PASS.
- [ ] **Step 5: Commit** `git commit -m "feat(sync): update one migrated root from its Redmine tree"`

---

### Task 6: Reports (per root and summary)

**Files:**
- Create: `sync/report.py`
- Modify: `report/messages.py` (PT-BR strings, all prefixed `SYNC_`)
- Test: `tests/test_sync_report.py`

**Interfaces:**
- Consumes: `RootResult` (Task 5), `Change`, `Reporter`.
- Produces:
  - `render_changes(changes: list[Change]) -> str`, the "ALTERAÇÕES" section:
    - grouped by item, in the order project, then tasks, then Faturamentos;
    - field lines read `Estado: Em andamento → Concluído`, and a cleared field reads `Comentário: <antigo> → (vazio)`;
    - then blocks for tasks/notes/files created, "não aplicado" (unresolved, entity) and "removido no Redmine — mantido no GLPI";
    - all text from `messages`.
  - `render_root_report(result: RootResult, apply_mode: bool) -> str` — `render_changes`, plus `Reporter(plan, apply_mode).render()` when `plan` is not `None`.
  - `render_sync_summary(sync_store, run_id: str, new_roots: list[tuple[int, str]]) -> str`:
    - counts of roots per state;
    - counts of changes per kind;
    - the list of new projects (RDM → GLPI or the failure);
    - every failed/skipped root with its detail.

- [ ] **Step 1: Write the failing tests:**
  - `test_field_line_uses_display_values`;
  - `test_cleared_field_shows_vazio`;
  - `test_unresolved_is_listed_as_not_applied`;
  - `test_summary_counts_add_up` (the per-state sum == number of roots; the per-kind sum == number of changes).
- [ ] **Step 2: Run** `python -m pytest tests/test_sync_report.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS. Also run `python -m pytest tests/test_container_labels.py -q`: new strings must not hard-code a container number.
- [ ] **Step 5: Commit** `git commit -m "feat(sync): PT-BR change report per root and run summary"`

---

### Task 7: The CLI — `sync_delta.py`

**Files:**
- Create: `sync_delta.py`
- Modify: `report/messages.py` (CLI strings)
- Test: `tests/test_sync_cli.py`

**Interfaces:**
- Consumes:
  - Tasks 1, 4, 5, 6;
  - `main.run_preflight`;
  - `batch.selection.pending_roots`, `REDMINE_PROJECTS`;
  - `batch.runner.run_batch`, `store.batch.BatchLedger`, `batch.report.render_summary`.
- Produces: `main(argv: list[str] | None = None) -> int`.
  - Flags:
    - `--project` (choices `REDMINE_PROJECTS`; omitted = all three in dict order);
    - `--issues` (comma list; restricts **both** phases);
    - `--limit`, `--apply`, `--yes`;
    - `--db` (default `DEFAULT_DB_PATH`), `--reports` (default `reports`);
    - `--only-new`, `--only-updates`;
    - `--force`: valid only with `--issues`; puts the named migrated roots into phase 2 whatever their watermark. Used for the idle check in Task 8; an unmigrated id stays refused.
  - Exit codes: `0` ok, `1` failed/aborted, `2` config.

Flow:
1. `load_settings`/`load_yaml`, `register_secrets`, print the mode line.
2. Open the clients and `run_preflight(glpi, redmine, mapping, issue_id=None)` **once**.
3. **Phase 1, new roots:** per project, `pending_roots(...)`, filtered by `--issues`.
   - Print the queue.
   - In apply mode, ask "sim" once for both phases (see step 4), then a `BatchLedger` run labelled `sync:<project>`, `run_batch(...)`, and its `resumo.txt`.
   - Each ok item → `Change(kind="project_created", glpi_id=<map Project id>)` in `sync_change` and `record_root(state="new")`.
4. **Phase 2, updates:**
   - `changed_roots(...)` per project, filtered by `--issues`, capped by `--limit`;
   - print the counts: roots to update and unreachable issues;
   - **one** confirmation for both phases: count of new + count of updates, asked before phase 1 writes anything, with `--yes` to skip;
   - `sync_store.start_run(mode)`;
   - for each root, `update_root(...)`, then:
     - `record_changes`;
     - `record_root(..., synced_at=result.synced_at if apply and state in (updated, unchanged) else None)`;
     - write `reports/<sync run id>/RDM<id>.txt`, swallowing `OSError` like `batch.runner`;
   - a failed root does not stop the run;
   - a dead GLPI session (an `ApiError` from preflight or renewal) does.
5. `finish_run`, write `reports/<sync run id>/resumo.txt` with `render_sync_summary`, and print it.

- [ ] **Step 1: Write the failing tests** (`update_root`, `pending_roots`, `changed_roots` and the clients monkeypatched):
  - `test_dry_run_is_default_and_asks_nothing`;
  - `test_apply_needs_sim` (input "não" → no `run_batch`, no `update_root` with `apply_mode=True`, exit 0 with the cancelled message);
  - `test_one_failed_root_does_not_stop_the_run`;
  - `test_only_new_skips_phase_two` / `test_only_updates_skips_phase_one`;
  - `test_issues_filter_applies_to_both_phases`;
  - `test_dry_run_does_not_set_synced_at`;
  - `test_force_queues_named_migrated_roots_only` (`--force` without `--issues` → exit 2).
- [ ] **Step 2: Run** `python -m pytest tests/test_sync_cli.py -q` → FAIL.
- [ ] **Step 3: Implement** `sync_delta.py`. Follow `migrate_batch.main()`'s structure and stdout reconfigure. The module docstring carries the usage lines.
- [ ] **Step 4: Run the whole suite** `python -m pytest tests -q` → all pass (390 + new).
- [ ] **Step 5: Commit** `git commit -m "feat(sync): sync_delta.py - new roots and updates in one supervised run"`

---

### Task 8: Live verification and documentation

**Files:**
- Modify: `CLAUDE.md` (Commands block and a new "Delta sync — `sync_delta.py`" section), `README.md` if it lists commands.

- [ ] **Step 1: Full dry-run.** Run `python sync_delta.py`.
  - Expect about 23 new roots in phase 1: 18 Telecom, 4 HYDRO, plus 19682 if it has no marker.
  - Expect about 148 roots in phase 2.
  - Read the `resumo.txt`.
- [ ] **Step 2: Idle check.** Pick 3 migrated roots absent from the phase-2 queue and run `python sync_delta.py --only-updates --issues <a>,<b>,<c>`. Add `--force` so they are queued regardless of the watermark. Expected: every root `unchanged`, **zero** `field_*` rows. Any diff here is a normalisation bug: fix it in `sync/diff.py`, with a test, before going on.
- [ ] **Step 3: Noise check.** Look over the phase-2 dry-run's `field_changed` rows for `content` and dates. A root whose Redmine journal shows only a file upload must show no field change.
- [ ] **Step 4: Live cleared-date probe.** On one root whose dry-run has a `field_cleared` date (if any), check that `PUT` with `null` clears the date: the re-read in Task 5 step 8 reports it. If GLPI refuses `null`, switch `cleared_value("date")` to `"NULL"` with a test and a dated comment.
- [ ] **Step 5: Limited apply.** Run `python sync_delta.py --issues <status-change root>,<new-file root>,<new-Faturamento root> --apply`. Check the three projects in the GLPI UI: Estado, the Documentos tab, and the Faturamento task with its tab.
- [ ] **Step 6: Re-run the same three in dry-run.** Expected: `unchanged`. The watermark moved, so they should not even be queued.
- [ ] **Step 7: Document.** Add the commands and a section to CLAUDE.md covering:
  - selection and watermark;
  - the margin and UTC−3;
  - what is never written (`date_creation`, entity, deletions, edited notes, task assignee);
  - the new tables;
  - the `migration_map` id-collision trap.

  Commit: `git commit -m "docs: delta sync"`.
