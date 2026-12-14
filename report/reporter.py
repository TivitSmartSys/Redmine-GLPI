"""Migration report (spec section 10).

The report is the primary functional requirement, not a side effect: every field
that does not reach GLPI must be visible here, with its Redmine name and value.
Section 7 closes the loop arithmetically - if the categories do not add up to the
number of source fields analysed, the migrator itself is broken.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from config.settings import MANDATORY_CONTAINER26_COLUMNS
from report import messages
from transform.mapper import FieldRecord, MappingResult, Outcome

WIDTH = 80
RULE = "=" * WIDTH
THIN = "-" * WIDTH

# How much of a note's text the report previews on its line. Long enough to
# recognise the note, short enough that a project with 14 of them stays readable.
NOTE_EXCERPT_CHARS = 100


@dataclass
class PlannedTask:
    """One descendant that becomes a GLPI ProjectTask."""

    issue: dict
    result: MappingResult
    depth: int
    parent_redmine_id: int | None
    glpi_id: int | None = None

    @property
    def issue_id(self) -> int:
        return int(self.issue["id"])


@dataclass
class PlannedFaturamento:
    """One tracker-15 issue that becomes a typed ProjectTask + container-26 row.

    Two payloads, two GLPI ids: `core`/`glpi_task_id` for the ProjectTask of
    type Faturamento, `result`/`glpi_id` for the container-26 row hanging off
    it. Before 2026-08-06 this was a single container-25 row on the Project,
    which is why the container payload keeps the plain name `result`.
    """

    issue: dict
    result: MappingResult          # container-26 columns
    core: MappingResult | None = None  # ProjectTask columns
    origin: str = "relation"  # 'relation' | 'child'
    glpi_task_id: int | None = None
    glpi_id: int | None = None
    written: bool = True  # False when degraded to report-only

    @property
    def issue_id(self) -> int:
        return int(self.issue["id"])


@dataclass
class SkippedChild:
    issue_id: int
    tracker_id: int | None
    tracker_name: str
    subject: str
    reason: str


@dataclass
class ProjectPlan:
    """Everything the migration intends to do for one root issue."""

    issue: dict
    core: MappingResult
    container15: MappingResult
    never_write: list[FieldRecord] = field(default_factory=list)
    tasks: list[PlannedTask] = field(default_factory=list)
    faturamento: list[PlannedFaturamento] = field(default_factory=list)
    skipped_children: list[SkippedChild] = field(default_factory=list)
    # PlannedAttachment list from transform.attachments. Deliberately NOT part
    # of all_records(): section 7 proves that every source FIELD landed in one
    # bucket, and a file is not a field. Attachments close their own arithmetic
    # in section 8.
    attachments: list = field(default_factory=list)
    # PlannedNote list from transform.notes. Out of all_records() for the same
    # reason as `attachments`, and named `notes_planned` because `notes` below
    # is already taken by the apply-time message log - a clash there would
    # silently swallow the tail of the report.
    notes_planned: list = field(default_factory=list)
    ignored_relations: list = field(default_factory=list)
    tree_failures: list = field(default_factory=list)
    tree_cycles: list = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    glpi_project_id: int | None = None
    # PlannedNode list from transform.tree, in pre-order.
    tree_nodes: list = field(default_factory=list)
    # redmine_id -> GLPI id, filled during --apply so the report can show the
    # Redmine -> GLPI correspondence required by spec section 10.
    glpi_ids: dict = field(default_factory=dict)
    # Redmine JOURNAL id -> GLPI Notepad id, filled by step 5 so step 6 can hang
    # a file off the note it arrived with. Deliberately a separate map: glpi_ids
    # is keyed by ISSUE id and journals are numbered independently, so one dict
    # would let a journal id silently answer a lookup for an issue.
    glpi_notepad_ids: dict = field(default_factory=dict)

    @property
    def issue_id(self) -> int:
        return int(self.issue["id"])

    def all_records(self) -> list[FieldRecord]:
        """Every field record from the project, its tasks and its invoices.

        The integrity check counts these, so a task field cannot escape it.
        """
        records = [*self.core.records, *self.container15.records]
        for task in self.tasks:
            records.extend(task.result.records)
        for item in self.faturamento:
            if item.core is not None:
                records.extend(item.core.records)
            records.extend(item.result.records)
        return records

    def outcome_counts(self) -> tuple[int, dict]:
        """(total, {outcome: count}) over all_records - the section-7 buckets.

        The ONE place this arithmetic lives, since 2026-09-10. Report section 7
        and the web panel's summary cards both read it; before that each had
        its own copy of the same loop, and the report's copy was the only one
        that checked its own sum. The cards could therefore have drifted
        silently while the text below them stayed correct.

        A record whose outcome is not one of the four keys is counted in
        `total` and in no bucket, which is deliberate: the sum then fails to
        match and both readers say so out loud. NEVER_WRITE is the outcome that
        must never appear here - those records live on plan.never_write, which
        all_records() excludes.
        """
        counts = {
            Outcome.WRITTEN: 0,
            Outcome.EMPTY_SOURCE: 0,
            Outcome.NO_COUNTERPART: 0,
            Outcome.UNRESOLVED: 0,
        }
        records = self.all_records()
        for record in records:
            if record.outcome in counts:
                counts[record.outcome] += 1
        return len(records), counts


class Reporter:
    def __init__(self, plan: ProjectPlan, apply_mode: bool = False):
        self._plan = plan
        self._apply = apply_mode
        self._lines: list[str] = []

    # -- rendering helpers -------------------------------------------------

    def _add(self, text: str = "") -> None:
        self._lines.append(text)

    def _section(self, title: str) -> None:
        self._add()
        self._add(title)
        self._add(THIN)

    def _records(self, records: list[FieldRecord], show_value: bool = True) -> None:
        if not records:
            self._add(messages.REPORT_NOTHING)
            return
        for record in sorted(
            records, key=lambda item: (item.origin, item.source_label.casefold())
        ):
            parts = [f"  - {record.source_label}"]
            if show_value and record.raw_value:
                parts.append(f' = "{record.raw_value}"')
            if record.origin:
                parts.append(f" [{record.origin}]")
            if record.detail:
                parts.append(f" — {record.detail}")
            self._add("".join(parts))

    # -- sections ----------------------------------------------------------

    def _header(self) -> None:
        issue = self._plan.issue
        self._add(RULE)
        self._add(messages.REPORT_TITLE.format(issue_id=self._plan.issue_id))
        self._add(messages.REPORT_MODE_APPLY if self._apply else messages.REPORT_MODE_DRY_RUN)
        self._add(
            messages.REPORT_GENERATED_AT.format(
                timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            )
        )
        self._add(RULE)

    def _section_what(self) -> None:
        plan = self._plan
        issue = plan.issue
        tracker = issue.get("tracker") or {}
        self._section(messages.REPORT_SECTION_1)
        self._add(
            messages.REPORT_PROJECT_LINE.format(name=issue.get("subject") or "")
        )
        self._add(
            messages.REPORT_ORIGIN_LINE.format(
                issue_id=plan.issue_id,
                tracker_id=tracker.get("id"),
                tracker_name=tracker.get("name") or "",
            )
        )
        self._entity_line()
        self._add(messages.REPORT_TASKS_LINE.format(count=len(plan.tasks)))
        self._add(messages.REPORT_FATURAMENTO_LINE.format(count=len(plan.faturamento)))

        if plan.tree_failures:
            self._add(
                messages.REPORT_TREE_FAILURES.format(
                    count=len(plan.tree_failures),
                    ids=", ".join(str(item[0]) for item in plan.tree_failures),
                )
            )
        if plan.tree_cycles:
            self._add(
                messages.REPORT_TREE_CYCLES.format(
                    ids=", ".join(str(item) for item in plan.tree_cycles)
                )
            )

        if plan.tree_nodes:
            self._add()
            self._add(messages.REPORT_TREE_HEADER)
            self._tree_lines()

        self._add()
        self._add(messages.REPORT_CORE_HEADER)
        self._payload_lines(plan.core)
        self._add()
        self._add(messages.REPORT_CONTAINER15_HEADER)
        self._payload_lines(plan.container15)

        if plan.tasks:
            self._add()
            self._add("  " + messages.REPORT_SECTION_TASKS)
            for task in plan.tasks:
                self._add()
                self._add(
                    messages.REPORT_TASK_ITEM.format(
                        issue_id=task.issue_id,
                        subject=task.issue.get("subject") or "",
                    )
                )
                self._payload_lines(task.result, indent=4)

        if plan.faturamento:
            self._add()
            self._add("  " + messages.REPORT_SECTION_FATURAMENTO)
            for item in plan.faturamento:
                self._add()
                self._add(
                    messages.REPORT_FATURAMENTO_ITEM.format(
                        issue_id=item.issue_id,
                        subject=item.issue.get("subject") or "",
                    )
                )
                # Two writes per Faturamento since 2026-08-06: the task first,
                # then the container-26 row that hangs off it. Rendered as two
                # blocks so the reader sees which payload goes where.
                if item.core is not None:
                    self._add("    " + messages.REPORT_FATURAMENTO_TASK_PAYLOAD)
                    self._payload_lines(item.core, indent=6)
                    self._add("    " + messages.REPORT_FATURAMENTO_ROW_PAYLOAD)
                    self._payload_lines(item.result, indent=6)
                else:
                    self._payload_lines(item.result, indent=4)

    def _payload_lines(self, result: MappingResult, indent: int = 4) -> None:
        written = result.by_outcome(Outcome.WRITTEN)
        pad = " " * indent
        if not written:
            self._add(messages.REPORT_NOTHING)
            return
        width = max(len(record.target_column) for record in written)
        for record in written:
            origin = f"   <- {record.source_label}" if record.source_label else ""
            self._add(
                f"{pad}{record.target_column:<{width}} = "
                f"{record.written_value!r}{origin}"
            )
        # The generated task comment is built by the mapper, not by a mapping
        # entry, so it needs its own line.
        comment = result.payload.get("comment")
        if comment and not any(r.target_column == "comment" for r in written):
            self._add(f"{pad}{messages.REPORT_TASK_COMMENT}")
            for line in str(comment).splitlines():
                self._add(f"{pad}  | {line}")

    def _tree_lines(self) -> None:
        """Redmine tree with each node's fate and its GLPI id when known."""
        from transform.tree import Disposition  # local import: avoids a cycle

        templates = {
            Disposition.PROJECT: messages.REPORT_TREE_PROJECT,
            Disposition.TASK: messages.REPORT_TREE_TASK,
            Disposition.FATURAMENTO: messages.REPORT_TREE_FATURAMENTO,
            Disposition.SKIPPED: messages.REPORT_TREE_SKIPPED,
        }
        for planned in self._plan.tree_nodes:
            glpi_id = self._plan.glpi_ids.get(planned.issue_id)
            fields = {
                "issue_id": planned.issue_id,
                "tracker": f"{planned.tracker_id} {planned.tracker_name}".strip(),
                "subject": planned.subject,
                "reason": planned.reason,
                "glpi": f" GLPI {glpi_id}" if glpi_id else "",
            }
            template = templates[planned.disposition]
            self._add(" " * (planned.depth * 2) + template.format(**fields))

    def _entity_line(self) -> None:
        """Where the project will be filed, and on whose authority.

        Read back off the record the mapper produced rather than recomputed:
        one source of truth for the entity, so the header can never disagree
        with sections 2/3/4 about what happened. Silent when the plan carries no
        entity record at all - a Mapper built without an entity resolver.
        """
        record = next(
            (r for r in self._plan.core.records if r.target_column == "entities_id"),
            None,
        )
        if record is None:
            return
        if record.outcome is Outcome.WRITTEN:
            self._add(
                messages.REPORT_ENTITY_LINE.format(
                    completename=record.detail,
                    entity_id=record.written_value,
                    client=record.raw_value,
                )
            )
        else:
            self._add(
                messages.REPORT_ENTITY_FALLBACK_LINE.format(
                    entity_id=record.written_value, reason=record.detail
                )
            )

    def _section_no_counterpart(self) -> None:
        self._section(messages.REPORT_SECTION_2)
        self._add(messages.REPORT_SECTION_2_INTRO)
        self._records(
            [r for r in self._plan.all_records() if r.outcome is Outcome.NO_COUNTERPART]
        )

    def _section_empty_source(self) -> None:
        self._section(messages.REPORT_SECTION_3)
        self._add(messages.REPORT_SECTION_3_INTRO)
        self._records(
            [r for r in self._plan.all_records() if r.outcome is Outcome.EMPTY_SOURCE],
            show_value=False,
        )

    def _section_unresolved(self) -> None:
        self._section(messages.REPORT_SECTION_4)
        self._add(messages.REPORT_SECTION_4_INTRO)
        self._records(
            [r for r in self._plan.all_records() if r.outcome is Outcome.UNRESOLVED]
        )

    def _section_mandatory(self) -> None:
        """Missing mandatory columns, split by whether they block the write.

        Container 15 refuses the project; container 26 only degrades the row.
        Reporting them under one heading would teach the wrong lesson right
        after the failure that made this distinction matter.
        """
        self._section(messages.REPORT_SECTION_5)
        self._add(messages.REPORT_SECTION_5_INTRO)

        blocking = [
            *self._plan.core.missing_mandatory,
            *self._plan.container15.missing_mandatory,
        ]
        non_blocking = []
        for item in self._plan.faturamento:
            if item.core is not None:
                non_blocking.extend(item.core.missing_mandatory)
            non_blocking.extend(item.result.missing_mandatory)
            non_blocking.extend(self._unmapped_mandatory(item))

        if not blocking and not non_blocking:
            self._add(messages.REPORT_NOTHING)
            return

        for header, records in (
            (messages.REPORT_SECTION_5_BLOCKING, blocking),
            (messages.REPORT_SECTION_5_NON_BLOCKING, non_blocking),
        ):
            if not records:
                continue
            self._add()
            self._add(header)
            for record in records:
                origin = f" [{record.origin}]" if record.origin else ""
                self._add(
                    f"  - {record.target_column}{origin} "
                    f"(origem: {record.source_label}) — {record.detail}"
                )

    @staticmethod
    def _unmapped_mandatory(item: PlannedFaturamento) -> list[FieldRecord]:
        """Mandatory container-26 columns that no mapping entry even claims.

        `missing_mandatory` can only report columns a mapping entry produced a
        record for. A column that no entry claims at all would otherwise vanish
        from section 5 entirely - exactly the silent gap spec 13 rule 7 forbids.

        Columns that ARE mapped are skipped here even when they did not reach
        the payload: an unresolved value already has its own FieldRecord, and
        emitting a second line would double-count it in the same section.
        """
        claimed = {
            record.target_column for record in item.result.records if record.target_column
        }
        return [
            FieldRecord(
                source_label=messages.REPORT_NO_SOURCE,
                outcome=Outcome.EMPTY_SOURCE,
                target_column=column,
                mandatory=True,
                origin=f"RDM {item.issue_id}",
                detail=messages.REPORT_MANDATORY_UNMAPPED,
            )
            for column in MANDATORY_CONTAINER26_COLUMNS
            if column not in item.result.payload and column not in claimed
        ]

    def _section_truncated(self) -> None:
        """Values cut to fit a VARCHAR(255) plugin column.

        Unnumbered on purpose. The value reached GLPI, so it belongs to the
        WRITTEN bucket and section 7's total must not move; but a truncation is
        the only place this migration knowingly loses source text, so it gets a
        block of its own and shows exactly which characters were dropped.
        """
        records = [record for record in self._plan.all_records() if record.truncated]
        self._section(messages.REPORT_SECTION_TRUNCATED)
        self._add(messages.REPORT_TRUNCATED_INTRO)
        if not records:
            self._add(messages.REPORT_TRUNCATED_NONE)
            return
        for record in records:
            self._add(
                messages.REPORT_TRUNCATED_LINE.format(
                    column=record.target_column,
                    source=record.source_label,
                    original=record.original_length,
                    limit=len(record.written_value or ""),
                )
            )
            kept = str(record.written_value or "")
            self._add(messages.REPORT_TRUNCATED_KEPT.format(value=kept))
            self._add(
                messages.REPORT_TRUNCATED_LOST.format(value=record.raw_value[len(kept):])
            )

    def _section_fallback(self) -> None:
        """List values written as a mapping entry's `fallback`.

        Unnumbered, like the truncated block: the field reached GLPI and stays
        in section 7's WRITTEN bucket. What the reader must still be able to
        see is the Redmine value that GLPI's list had no place for.
        """
        records = [r for r in self._plan.all_records() if r.fallback_from]
        self._section(messages.REPORT_SECTION_FALLBACK)
        self._add(messages.REPORT_FALLBACK_INTRO)
        if not records:
            self._add(messages.REPORT_FALLBACK_NONE)
            return
        for record in records:
            self._add(
                messages.REPORT_FALLBACK_LINE.format(
                    column=record.target_column,
                    source=record.source_label,
                    origin=f", {record.origin}" if record.origin else "",
                    original=record.fallback_from,
                    fallback=record.fallback_to,
                )
            )

    def _section_skipped_children(self) -> None:
        self._section(messages.REPORT_SECTION_SKIPPED)
        self._add(messages.REPORT_SECTION_SKIPPED_INTRO)
        if not self._plan.skipped_children:
            self._add(messages.REPORT_NOTHING)
            return
        for child in self._plan.skipped_children:
            self._add(
                "  "
                + messages.REPORT_SKIPPED_LINE.format(
                    tracker=f"{child.tracker_id} {child.tracker_name}".strip(),
                    issue_id=child.issue_id,
                    subject=child.subject,
                    reason=child.reason,
                )
            )

    def _section_relations(self) -> None:
        self._section(messages.REPORT_SECTION_RELATIONS)
        self._add(messages.REPORT_SECTION_RELATIONS_INTRO)
        if not self._plan.ignored_relations:
            self._add(messages.REPORT_NOTHING)
            return
        for related in self._plan.ignored_relations:
            self._add(
                messages.REPORT_RELATION_LINE.format(
                    issue_id=related.issue_id,
                    tracker=f"{related.tracker_id} {related.tracker_name}".strip(),
                    subject=related.subject,
                    relation_type=related.relation_type,
                )
            )

    def _section_never_write(self) -> None:
        self._section(messages.REPORT_SECTION_6)
        self._records(self._plan.never_write, show_value=False)

    def _section_integrity(self) -> tuple[bool, dict[str, int]]:
        """Prove arithmetically that no source field was dropped."""
        total, counts = self._plan.outcome_counts()
        parts_sum = sum(counts.values())

        self._section(messages.REPORT_SECTION_7)
        self._add(messages.REPORT_INTEGRITY_INTRO)
        self._add(messages.REPORT_INTEGRITY_TOTAL.format(total=total))
        self._add(messages.REPORT_INTEGRITY_WRITTEN.format(count=counts[Outcome.WRITTEN]))
        self._add(messages.REPORT_INTEGRITY_EMPTY.format(count=counts[Outcome.EMPTY_SOURCE]))
        self._add(
            messages.REPORT_INTEGRITY_NO_COUNTERPART.format(
                count=counts[Outcome.NO_COUNTERPART]
            )
        )
        self._add(
            messages.REPORT_INTEGRITY_UNRESOLVED.format(count=counts[Outcome.UNRESOLVED])
        )
        parts = " + ".join(str(value) for value in counts.values())
        ok = parts_sum == total
        self._add(
            messages.REPORT_INTEGRITY_OK.format(parts=parts, total=total)
            if ok
            else messages.REPORT_INTEGRITY_FAIL.format(parts=parts_sum, total=total)
        )
        return ok, counts

    def _section_attachments(self) -> bool:
        """Section 8: every Redmine attachment and where it goes.

        Grouped by host so the reader sees the answer to the actual question -
        "which files end up on the project and which on each task". Files with
        no host are listed separately: they are not a failure, they are the
        documented consequence of an issue being out of scope.
        """
        from transform.attachments import (  # local import: avoids a cycle
            AttachmentOutcome,
            FAILED_OUTCOMES,
            SKIPPED_OUTCOMES,
            SUCCESS_OUTCOMES,
        )

        planned = self._plan.attachments
        self._section(messages.REPORT_SECTION_8)
        self._add(messages.REPORT_SECTION_8_INTRO)

        if not planned:
            self._add(messages.REPORT_ATTACHMENT_NONE)
            return True

        hosted = [item for item in planned if item.host_itemtype]
        homeless = [item for item in planned if not item.host_itemtype]

        for group in (hosted, homeless):
            if not group:
                continue
            if group is homeless:
                self._add()
                self._add(messages.REPORT_ATTACHMENT_SKIPPED_HEADER)
            for label, items in _group_by_host(group):
                self._add()
                self._add(
                    messages.REPORT_ATTACHMENT_HOST.format(
                        label=label,
                        count=sum(1 for item in items if item.attachment_id),
                        size=_human_size(sum(item.filesize for item in items)),
                    )
                )
                for item in items:
                    if not item.attachment_id:
                        # Placeholder for an issue we could not read at all.
                        self._add(messages.REPORT_ATTACHMENT_DETAIL.format(
                            detail=item.detail
                        ))
                        continue
                    self._add(
                        messages.REPORT_ATTACHMENT_LINE.format(
                            filename=item.filename,
                            size=_human_size(item.filesize),
                            status=_attachment_status(item),
                        )
                    )
                    if item.host_journal_id:
                        self._add(
                            messages.REPORT_ATTACHMENT_ALSO_NOTE.format(
                                journal_id=item.host_journal_id
                            )
                        )
                    if item.detail:
                        self._add(
                            messages.REPORT_ATTACHMENT_DETAIL.format(detail=item.detail)
                        )
                    if item.warning:
                        self._add(
                            messages.REPORT_ATTACHMENT_WARNING.format(
                                warning=item.warning
                            )
                        )

        # Own arithmetic, mirroring section 7 but counting files.
        real = [item for item in planned if item.attachment_id]
        counts = {
            "pending": sum(
                1 for item in real if item.outcome is AttachmentOutcome.PLANNED
            ),
            "done": sum(1 for item in real if item.outcome in SUCCESS_OUTCOMES),
            "skipped": sum(1 for item in real if item.outcome in SKIPPED_OUTCOMES),
            "failed": sum(1 for item in real if item.outcome in FAILED_OUTCOMES),
        }
        total = len(real)
        parts_sum = sum(counts.values())

        self._add()
        self._add(messages.REPORT_ATTACHMENT_TOTALS.format(total=total))
        self._add(messages.REPORT_ATTACHMENT_PENDING.format(count=counts["pending"]))
        self._add(messages.REPORT_ATTACHMENT_DONE.format(count=counts["done"]))
        self._add(messages.REPORT_ATTACHMENT_SKIPPED.format(count=counts["skipped"]))
        self._add(messages.REPORT_ATTACHMENT_FAILED.format(count=counts["failed"]))
        parts = " + ".join(str(value) for value in counts.values())
        ok = parts_sum == total
        self._add(
            messages.REPORT_ATTACHMENT_OK.format(parts=parts, total=total)
            if ok
            else messages.REPORT_ATTACHMENT_FAIL.format(parts=parts_sum, total=total)
        )
        return ok

    def _section_notes(self) -> bool:
        """Section 9: every Redmine journal entry and where it goes.

        Grouped by host, exactly like section 8, because the reader's question
        is the same one - "which notes end up on the project and which on each
        task". Two deliberate differences from the attachment section:

        1. History-only entries (a status change with no text) are NOT listed
           one per line. RDM 16467 alone has 63 of them; they would bury the 14
           notes that matter. They get one aggregate line per host and are
           still counted, so nothing disappears silently.
        2. Each migrated note shows a one-line excerpt of its text, so the plan
           can be checked against Redmine without opening both side by side.
        """
        from transform.notes import (  # local import: avoids a cycle
            FAILED_OUTCOMES,
            NoteOutcome,
            SKIPPED_OUTCOMES,
            SUCCESS_OUTCOMES,
        )

        planned = self._plan.notes_planned
        self._section(messages.REPORT_SECTION_9)
        self._add(messages.REPORT_SECTION_9_INTRO)

        # Text is what makes a journal entry a note. A file uploaded with no
        # comment beside it is history, and its file reaches GLPI through the
        # Documentos tab of its item - reported in section 8, not here.
        real = [item for item in planned if item.journal_id and item.has_text]
        if not real:
            self._add(messages.REPORT_NOTE_NONE)
            # Still fall through to the arithmetic: a tree can be all history.

        hosted = [item for item in real if item.host_itemtype]
        homeless = [item for item in real if not item.host_itemtype]
        # History-only entries never reach a host, so they are counted per
        # issue and shown under whichever host label their issue carries.
        history_by_label: dict[str, int] = {}
        for item in planned:
            if item.outcome is NoteOutcome.HISTORY_ONLY:
                label = item.host_label or str(item.issue_id)
                history_by_label[label] = history_by_label.get(label, 0) + 1

        for group in (hosted, homeless):
            if not group:
                continue
            if group is homeless:
                self._add()
                self._add(messages.REPORT_NOTE_SKIPPED_HEADER)
            for label, items in _group_by_host(group):
                self._add()
                self._add(
                    messages.REPORT_NOTE_HOST.format(label=label, count=len(items))
                )
                for item in items:
                    self._add(
                        messages.REPORT_NOTE_LINE.format(
                            journal_id=item.journal_id,
                            author=item.author or "?",
                            created_on=item.created_on or "?",
                            status=_note_status(item),
                        )
                    )
                    if item.private:
                        self._add(messages.REPORT_NOTE_PRIVATE_TAG)
                    self._add(
                        messages.REPORT_NOTE_TEXT.format(
                            text=_note_excerpt(item.text)
                        )
                    )
                    if item.attachment_names:
                        self._add(
                            messages.REPORT_NOTE_FILES.format(
                                names=", ".join(item.attachment_names)
                            )
                        )
                    if item.detail:
                        self._add(messages.REPORT_NOTE_DETAIL.format(detail=item.detail))
                # The history count belongs to the host, not to any one note.
                history = history_by_label.pop(label, 0)
                if history:
                    self._add(messages.REPORT_NOTE_HISTORY_ONLY.format(count=history))

        # Issues whose journals are ALL history-only never appear above, so
        # their counts would otherwise vanish. They are the common case.
        for label, count in history_by_label.items():
            self._add()
            self._add(messages.REPORT_NOTE_HOST_NO_TEXT.format(label=label))
            self._add(messages.REPORT_NOTE_HISTORY_ONLY.format(count=count))

        # Own arithmetic, mirroring sections 7 and 8 but counting notes.
        real = [item for item in planned if item.journal_id]
        counts = {
            "pending": sum(1 for item in real if item.outcome is NoteOutcome.PLANNED),
            "done": sum(1 for item in real if item.outcome in SUCCESS_OUTCOMES),
            "skipped": sum(1 for item in real if item.outcome in SKIPPED_OUTCOMES),
            "failed": sum(1 for item in real if item.outcome in FAILED_OUTCOMES),
        }
        total = len(real)
        parts_sum = sum(counts.values())

        self._add()
        self._add(messages.REPORT_NOTE_TOTALS.format(total=total))
        self._add(messages.REPORT_NOTE_PENDING.format(count=counts["pending"]))
        self._add(messages.REPORT_NOTE_DONE.format(count=counts["done"]))
        self._add(messages.REPORT_NOTE_SKIPPED.format(count=counts["skipped"]))
        self._add(messages.REPORT_NOTE_FAILED.format(count=counts["failed"]))
        parts = " + ".join(str(value) for value in counts.values())
        ok = parts_sum == total
        self._add(
            messages.REPORT_NOTE_OK.format(parts=parts, total=total)
            if ok
            else messages.REPORT_NOTE_FAIL.format(parts=parts_sum, total=total)
        )
        return ok

    # -- public API --------------------------------------------------------

    def render(self) -> str:
        self._lines = []
        self._header()
        self._section_what()
        self._section_no_counterpart()
        self._section_empty_source()
        self._section_unresolved()
        self._section_mandatory()
        self._section_truncated()
        self._section_fallback()
        self._section_skipped_children()
        self._section_relations()
        self._section_never_write()
        self._integrity_ok, _ = self._section_integrity()
        self._attachments_ok = self._section_attachments()
        self._notes_ok = self._section_notes()

        for note in self._plan.notes:
            self._add()
            self._add(note)

        self._add()
        self._add(RULE)
        if not self._apply:
            self._add(messages.REPORT_NOTHING_WRITTEN)
            self._add(RULE)
        return "\n".join(self._lines)

    def save(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.render(), encoding="utf-8")
        return target


def _group_by_host(items: list) -> list[tuple[str, list]]:
    """Attachments or notes grouped by host label, in the order they were planned.

    Pre-order matters here: the project comes first, then its tasks in tree
    order, which is the order the reader already knows from section 1.
    """
    groups: dict[str, list] = {}
    order: list[str] = []
    for item in items:
        label = item.host_label or str(item.issue_id)
        if label not in groups:
            groups[label] = []
            order.append(label)
        groups[label].append(item)
    return [(label, groups[label]) for label in order]


def _attachment_status(item) -> str:
    """PT-BR status label for one attachment, GLPI id filled in when known."""
    template = messages.REPORT_ATTACHMENT_STATUS.get(
        str(item.outcome.value), str(item.outcome.value)
    )
    return template.format(glpi_id=item.glpi_document_id or "?")


def _note_status(item) -> str:
    """PT-BR status label for one note, GLPI id filled in when known."""
    template = messages.REPORT_NOTE_STATUS.get(
        str(item.outcome.value), str(item.outcome.value)
    )
    return template.format(glpi_id=item.glpi_notepad_id or "?")


def _note_excerpt(text: str, limit: int = NOTE_EXCERPT_CHARS) -> str:
    """One-line preview of a note.

    The report is a plan, not an archive: the reader needs to recognise which
    note a line refers to, and the full text is in Redmine (and, after --apply,
    in GLPI). Newlines are collapsed so one note stays one line.
    """
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 1].rstrip() + "…"


def _human_size(size: int) -> str:
    """Byte count as KB/MB. Display only - never used for a decision."""
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def default_report_path(issue_id: int, directory: str | Path = ".") -> Path:
    """report_<issue_id>_<timestamp>.txt, per spec section 10."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return Path(directory) / f"report_{issue_id}_{stamp}.txt"
