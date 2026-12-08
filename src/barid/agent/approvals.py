"""The committed approvals: which recommendation a person approved, as what work order, and when.

``approvals.yaml`` lists them. A store build applies them after it writes the ledger
(:func:`barid.agent.build.ledger_from_sessions`), with the approval and grading times the file
states, so building a store twice gives the same store. An approval names a finding three
ways: the session, its number in the diagnosis (1-based, as the report shows it) and the
digest of its claim. A finding that moved or changed its wording, as a new recording of the
session would, fails the build loudly rather than lending the approval to another claim.

Any finding that recommends an action can be approved, with or without a saving estimate:
what is worth doing is the person's decision. A finding Barid could not size is graded by
its work order's M&V Outcome alone, and counts as not quantified in the ledger's accuracy.

An approval has happened in a store only when its work was applied within the store's
horizon (:mod:`barid.agent.horizon`). The end-2025 snapshot therefore carries the judgment as
proposed, and the campus through 2026-10-31 carries it approved under its work order and
graded by that work order's M&V Outcome.

Once the inbox is built, each applied approval also becomes an ``approve`` command on every
card its judgment explains (:func:`approval_commands`), applied through
:mod:`barid.agent.commands`, so the approval is a ``Decision`` in the hash-chained ledger like
any other person's. The file's ``commands`` are the other things people did after the recorded
answers (an expectation, a confirmation, a note and its retraction, a plain approval); each is
applied in a store that holds its card and whose data reaches its time, all in time order.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

import relate
import yaml
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from barid.agent.commands import Command, parse
from barid.agent.digest import digest
from barid.agent.horizon import store_horizon
from barid.agent.ledger import approve, grade, judgment_id
from barid.agent.session import SessionRecord
from barid.agent.settings import QUERIES
from barid.catalog import Catalog
from barid.schema import Label, Rel

__all__ = [
    "Approval",
    "ApprovalError",
    "Approvals",
    "FollowUp",
    "apply_approvals",
    "approval_commands",
    "claim_digest",
    "judgment_for",
    "load_approvals",
    "resolve_card",
]


class ApprovalError(ValueError):
    """The approvals file does not match the recorded sessions or the store."""


def claim_digest(claim: str) -> str:
    """The first 12 hex digits of the claim's sha256: how the approvals file names a claim."""
    return digest(claim).removeprefix("sha256:")[:12]


class Approval(BaseModel):
    """One approved recommendation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    session: str
    finding: int = Field(ge=1)
    """The finding's number in the diagnosis, from 1."""
    claim: str = Field(pattern=r"^[0-9a-f]{12}$")
    """:func:`claim_digest` of the finding's claim."""
    work_order: str
    """The intervention id the work was carried out and verified under."""
    by: str
    """A role, never a personal name."""
    applied_on: dt.date
    approved_at: AwareDatetime


class FollowUp(BaseModel):
    """A person's command after a recorded answer, on the card the answer explains; or a standing
    note, which follows no answer."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    session: str | None = None
    """The session whose answer it follows; it applies only where that session is recorded. None
    for a standing note: what a person told the inbox before any recorded answer, applied in every
    store that holds its card and whose data reaches its time."""
    finding: int | None = Field(default=None, ge=1)
    """The session's finding about the card, when one cites it: a rebuild may give that finding a
    card of its own, and the command then goes to the card the finding's judgment explains."""
    claim: str | None = Field(default=None, pattern=r"^[0-9a-f]{12}$")
    command: Command


class Approvals(BaseModel):
    """The whole file: the approvals, the commands that followed, and when the ledger was graded."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    graded_at: AwareDatetime
    approvals: list[Approval]
    commands: list[FollowUp] = Field(default_factory=list[FollowUp])

    @model_validator(mode="after")
    def _ordered(self) -> Approvals:
        keys = [(a.session, a.finding) for a in self.approvals]
        if len(set(keys)) != len(keys):
            msg = "a finding is approved twice"
            raise ValueError(msg)
        for a in self.approvals:
            if not a.approved_at.date() <= a.applied_on < self.graded_at.date():
                msg = (
                    f"{a.session} finding {a.finding}: approved {a.approved_at.isoformat()}, applied "
                    f"{a.applied_on.isoformat()} and graded {self.graded_at.isoformat()} are out of order"
                )
                raise ValueError(msg)
        return self


def load_approvals(path: Path) -> Approvals:
    try:
        return Approvals.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except ValueError as exc:
        msg = f"{path}: {exc}"
        raise ApprovalError(msg) from exc


def judgment_for(approval: Approval, record: SessionRecord) -> str:
    """The id of the judgment ``approval`` approves, checked against the recorded finding."""
    findings = record.diagnosis.findings
    where = f"approval of {record.id} finding {approval.finding}"
    if approval.finding > len(findings):
        msg = f"{where}: the session has {len(findings)} findings"
        raise ApprovalError(msg)
    index = approval.finding - 1
    finding = findings[index]
    if claim_digest(finding.claim) != approval.claim:
        msg = (
            f"{where}: it now reads {finding.claim[:80]!r}... (claim {claim_digest(finding.claim)}), "
            f"not the claim {approval.claim} that was approved; re-key the approval "
            f"(`barid agent findings {record.id}` lists the digests)"
        )
        raise ApprovalError(msg)
    if not finding.recommended_action.strip():
        msg = f"{where}: the finding recommends no action to approve"
        raise ApprovalError(msg)
    if record.as_of is not None and approval.approved_at.date() < dt.date.fromisoformat(record.as_of):
        msg = f"{where}: approved before the judgment's date {record.as_of}"
        raise ApprovalError(msg)
    return judgment_id(record.id, index, finding.claim)


def apply_approvals(
    db: relate.Connection,
    approvals: Approvals,
    records: Mapping[str, SessionRecord],
    *,
    horizon: dt.date | None,
) -> dict[str, int]:
    """Apply each approval whose session is in ``records`` and whose work falls within ``horizon``.

    Then grade the ledger at the file's ``graded_at``. An approval of a session that did not
    verify, or of work after the horizon, is pending: counted, not applied. Its work order must
    exist in a store where it applies, so M&V can grade it.
    """
    applied = pending = 0
    for approval in approvals.approvals:
        record = records.get(approval.session)
        if record is None or horizon is None or approval.applied_on > horizon:
            pending += 1
            continue
        found = db.execute(
            f"MATCH (i:{Label.INTERVENTION} {{id: $id}}) RETURN count(i) AS n LIMIT 1",
            {"id": approval.work_order},
        ).fetchall()
        if not int(found[0]["n"]):
            msg = (
                f"approval of {approval.session} finding {approval.finding}: work order "
                f"{approval.work_order} is not in the store, though it was applied within its horizon"
            )
            raise ApprovalError(msg)
        approve(
            db,
            judgment_for(approval, record),
            by=approval.by,
            applied_on=approval.applied_on,
            work_order=approval.work_order,
            at=approval.approved_at,
        )
        applied += 1
    graded = grade(db, at=approvals.graded_at) if applied else []
    return {
        "agent_approvals": applied,
        "agent_approvals_pending": pending,
        "agent_graded": sum(1 for g in graded if g.verdict is not None),
    }


_EXPLAINED_AND_APPROVED = f"""
MATCH (c:{Label.INBOX_ITEM})-[:{Rel.EXPLAINED_BY}]->(j:{Label.JUDGMENT} {{id: $judgment}})
WHERE j.approved_at IS NOT NULL
RETURN c.id AS card
ORDER BY card
LIMIT 50
"""


def approval_commands(
    db: relate.Connection,
    approvals: Approvals,
    records: Mapping[str, SessionRecord],
    *,
    last_day: dt.date | Literal["store"] | None = "store",
    waiting: list[str] | None = None,
) -> list[Command]:
    """The commands a build applies to this store, in time order.

    First the ``approve`` command of each card an applied approval's judgment explains (an
    approval that did not apply in this store gives none; its id is derived from the claim and
    the card, so a rebuild issues the same commands). Then each follow-up command of a recorded
    session whose card is in the store (a retract: whose note is) and whose time falls on or
    before the store's last day of data (``last_day``; by default read from the store).

    ``waiting`` collects the ids of the commands that fall within the store's data but whose card
    (or, for a retract, whose note) the store does not hold yet: a card of an ended finding exists
    only once a judgment is about it, so these land in the build after the recordings.
    """
    commands: list[tuple[dt.datetime, int, Command]] = []
    for approval in approvals.approvals:
        record = records.get(approval.session)
        if record is None:
            continue
        judgment = judgment_for(approval, record)
        for row in db.execute(_EXPLAINED_AND_APPROVED, {"judgment": judgment}).fetchall():
            card = str(row["card"])
            command = {
                "id": f"approval-{approval.claim}-{hashlib.sha256(card.encode()).hexdigest()[:8]}",
                "kind": "approve",
                "target": card,
                "role": approval.by,
                "at": approval.approved_at.isoformat(timespec="seconds"),
                "work_order": approval.work_order,
            }
            commands.append((approval.approved_at, len(commands), parse(command)))
    if approvals.commands:
        end = _last_day(db) if last_day == "store" else last_day
        kept: set[str] = set()
        for follow in sorted(approvals.commands, key=lambda f: dt.datetime.fromisoformat(f.command.at)):
            command = follow.command
            at = dt.datetime.fromisoformat(command.at)
            followed = follow.session is None or follow.session in records
            if not followed or end is None or at.date() > end:
                continue
            if command.kind != "retract" and (card := resolve_card(db, command.target, at=command.at)):
                command = command.model_copy(update={"target": card})
            if command.kind == "retract":
                note = command.target.removeprefix("F-")
                present = note in kept or _exists(db, Label.FEEDBACK, command.target)
            elif follow.session is None:
                present = _exists(db, Label.INBOX_ITEM, command.target)
            else:
                command = _on_its_card(db, follow, records[follow.session], command)
                present = command is not None
            if present and command is not None:
                kept.add(command.id)
                commands.append((at, len(commands), command))
            elif waiting is not None and _waits(db, follow.command, waiting):
                waiting.append(follow.command.id)
    return [c for _, _, c in sorted(commands, key=lambda c: (c[0], c[1]))]


_EXPLAINED = f"""
MATCH (c:{Label.INBOX_ITEM})-[:{Rel.EXPLAINED_BY}]->(:{Label.JUDGMENT} {{id: $judgment}})
RETURN c.id AS card
ORDER BY card
LIMIT 1
"""


def _on_its_card(
    db: relate.Connection, follow: FollowUp, record: SessionRecord, command: Command
) -> Command | None:
    """``command`` (the follow-up's, its card already resolved in this store when the store holds
    it) on its card; when the store names that card otherwise, on the card the session's finding
    explains; None when neither is in the store. A card several sessions' judgments are about is
    explained by one of them, so the resolved card comes first."""
    if _exists(db, Label.INBOX_ITEM, command.target):
        return command
    if follow.finding is None or follow.finding > len(record.diagnosis.findings):
        return None
    finding = record.diagnosis.findings[follow.finding - 1]
    if claim_digest(finding.claim) != follow.claim:
        return None
    judgment = judgment_id(record.id, follow.finding - 1, finding.claim)
    rows = db.execute(_EXPLAINED, {"judgment": judgment}).fetchall()
    return command.model_copy(update={"target": str(rows[0]["card"])}) if rows else None


_CARD_REF = f"""
MATCH (c:{Label.INBOX_ITEM})
WHERE (c.id = $ref OR c.id STARTS WITH $prefix) AND ($upto IS NULL OR c.id <= $upto)
RETURN c.id AS id
ORDER BY c.id = $ref DESC, c.opened_at DESC, c.id DESC
LIMIT 1
"""


def resolve_card(db: relate.Connection, ref: str, *, at: str | None = None) -> str | None:
    """The card ``ref`` names in this store: a card id, or ``C-<rule>:<unit>`` for the latest card of
    that rule on that unit (a plan names a card that way, so a change in how episodes are cut into
    cards does not orphan it). With ``at`` (a command's time), the latest card raised for an episode
    that began by then: a command acts on the card in front of the person when they gave it, never
    on a later episode's. None when the store holds no such card."""
    short = ref.count(":") == 1
    prefix = f"{ref}:" if short else ref
    upto = f"{prefix}{_stamp(at)}" if short and at is not None else None
    rows = db.execute(_CARD_REF, {"ref": ref, "prefix": prefix, "upto": upto}).fetchall()
    return str(rows[0]["id"]) if rows else None


def _stamp(at: str) -> str:
    """An instant as the suffix of a finding's id (``YYYYMMDDTHHMM``), in its own offset."""
    return dt.datetime.fromisoformat(at).strftime("%Y%m%dT%H%M")


_FINDING_OF = f"""
MATCH (f:{Label.FINDING} {{rule_id: $rule}})-[:ON]->(:{Label.ADDRESSABLE} {{id: $unit}})
WHERE f.id <= $upto
RETURN count(f) AS n
LIMIT 1
"""


def _waits(db: relate.Connection, command: Command, waiting: list[str]) -> bool:
    """Whether a command left out here waits for its card: the store holds a finding of the card's
    rule on its unit (a retract: its note's command waits). A command about another site's card
    does not wait in this store."""
    if command.kind == "retract":
        return command.target.removeprefix("F-") in waiting
    parts = command.target.removeprefix("C-").split(":")
    if len(parts) not in (2, 3):
        return False
    upto = f"{parts[0]}:{parts[1]}:{_stamp(command.at)}"
    rows = db.execute(_FINDING_OF, {"rule": parts[0], "unit": parts[1], "upto": upto}).fetchall()
    return bool(int(rows[0]["n"]))


def _exists(db: relate.Connection, label: str, node: str) -> bool:
    rows = db.execute(f"MATCH (n:{label} {{id: $id}}) RETURN count(n) AS n LIMIT 1", {"id": node}).fetchall()
    return bool(int(rows[0]["n"]))


def _last_day(db: relate.Connection) -> dt.date | None:
    horizon = store_horizon(db, Catalog.load(QUERIES))
    return None if horizon is None else horizon.last_day
