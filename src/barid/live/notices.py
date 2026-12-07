"""Notices: when the live twin posts a card that needs a person, the facility team is told.

**Which cards.** A card *needs you* when memory leaves it ``new``, the inbox's own rule
(``agent_inbox``: state ``new`` is "needs you"), so a card a note keeps quiet (``suppressed``) is
never sent. A notice goes out only for a card the live twin itself posted, the first time the
ledger records it, about a finding seen on the live feed: nothing from the committed store's
history, and nothing again on a restart, since a card the ledger already holds is not posted
twice. Its id is ``N-<card>``, and each channel delivers it once (``N-<card>-<channel>`` is a key).

**What.** One JSON object (:func:`render`): the card's title, where, since when, the kWh of
electricity at stake with its basis, a link path into the app, and a ``text`` line that a chat
tool's incoming webhook shows as a message. Nothing below the card: no readings, no guest data,
no ids of people. The bytes are the same on every channel and every retry.

**Channels**, each one ``Notice`` node NOTICE_OF the card (who was told, what, when, how it went):

* the notices file, ``notices/notices.jsonl`` in the live working folder: always written, one line
  per notice, synced before the node records it;
* a webhook, off until ``--notify-webhook`` (or ``BARID_NOTIFY_WEBHOOK``) names an ``https://`` URL,
  or an ``http://`` one on this machine: one POST per notice, signed with HMAC-SHA256 in
  ``X-Barid-Signature-256`` when ``BARID_NOTIFY_SECRET`` is set. Redirects are refused, and the
  graph and the logs name only the receiver's origin, never its path, which often holds a token.

**Safety.** The nodes are written right after the cards' transaction commits and before the ledger
records the cards, so a crash in between posts the cards again and finds the nodes. Nothing is
sent on the ingest path: a background thread posts, with a short timeout and a few retries with
backoff, and hands each outcome back to the live run's one writer, which records it (``sent``, or
``failed`` with the last error). A notice still ``pending`` when the run stops is sent by the next
run, so delivery is at least once: the receiver drops a repeat by ``X-Barid-Notice``, the same id
on every attempt.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import ipaddress
import json
import os
import queue
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import relate

from barid.errors import RefusedError
from barid.ingest.derive import stamp
from barid.obs import log
from barid.schema import Label, Rel
from barid.store import transaction

__all__ = [
    "FILE",
    "NOTICE_HEADER",
    "NOTIFY_SECRET_ENV",
    "NOTIFY_WEBHOOK_ENV",
    "SIGNATURE_HEADER",
    "Notices",
    "Outcome",
    "Posted",
    "Sender",
    "Webhook",
    "delivery_id",
    "notice_counts",
    "notice_id",
    "render",
    "sign",
    "webhook",
]

NOTIFY_WEBHOOK_ENV = "BARID_NOTIFY_WEBHOOK"
NOTIFY_SECRET_ENV = "BARID_NOTIFY_SECRET"  # noqa: S105 - the variable's name, not a secret
FILE = "notices.jsonl"
NOTICE_HEADER = "X-Barid-Notice"
SIGNATURE_HEADER = "X-Barid-Signature-256"
FORMAT = 1
"""Version of the notice's JSON; bumped only when a key changes meaning or goes away."""

Channel = Literal["file", "webhook"]
State = Literal["pending", "sent", "failed"]

_RETRIED = frozenset({408, 425, 429, 500, 502, 503, 504})
"""HTTP statuses a later attempt can fix; any other non-2xx answer fails the notice at once."""


# --- the webhook ----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Webhook:
    """Where notices are POSTed, and how hard to try."""

    url: str
    secret: bytes | None = field(default=None, repr=False)
    timeout_s: float = 5.0
    """Per attempt: connecting, sending and reading the answer."""
    attempts: int = 4
    backoff_s: float = 1.0
    """The wait before the second attempt, doubled before each later one."""
    drain_s: float = 10.0
    """When the run stops, how long the notices in hand may take before they are left pending."""

    @property
    def receiver(self) -> str:
        """The receiver's origin, all the graph and the logs name: the path often holds a token."""
        parts = urlsplit(self.url)
        return f"{parts.scheme}://{parts.netloc}"

    @property
    def loopback(self) -> bool:
        return _is_loopback(urlsplit(self.url).hostname or "")


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def webhook(url: str, *, secret: str | None = None, **tuning: Any) -> Webhook:
    """The webhook ``url`` names, or :class:`~barid.errors.RefusedError` (three lines, exit 4).

    Only ``https://``, or ``http://`` to this machine (``localhost``, ``127.0.0.0/8``, ``::1``): a
    notice says what is wrong in a building and, signed, proves it came from Barid, so it never
    crosses a network in clear text. Credentials in the URL are refused too: the shared secret
    goes in ``BARID_NOTIFY_SECRET``, never on a command line.
    """
    parts = urlsplit(url.strip())
    host = parts.hostname or ""
    shown = f"{parts.scheme}://{host}" if parts.scheme and host else "the URL given"
    next_step = (
        "give an https:// URL, or http://127.0.0.1:PORT/ for a receiver on this machine; "
        f"unset {NOTIFY_WEBHOOK_ENV} to turn notices off"
    )
    if not host or parts.scheme not in ("https", "http"):
        raise RefusedError(f"refused the notice webhook {shown}", "it is not an http(s) URL", next_step)
    if parts.scheme == "http" and not _is_loopback(host):
        raise RefusedError(
            f"refused the notice webhook {shown}",
            "plain http may only reach this machine; anything else needs https",
            next_step,
        )
    if parts.username is not None or parts.password is not None:
        raise RefusedError(
            f"refused the notice webhook {shown}",
            "the URL carries credentials",
            f"take them out of the URL; put a shared secret in {NOTIFY_SECRET_ENV} to sign notices",
        )
    key = None if not secret else secret.encode()
    return Webhook(url.strip(), key, **tuning)


def sign(secret: bytes, body: bytes) -> str:
    """The signature header's value: ``sha256=`` and the hex HMAC-SHA256 of the body's bytes."""
    return "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()


@dataclass(frozen=True, slots=True)
class Outcome:
    """What one delivery came to, handed from the sender to the live run's writer."""

    id: str
    state: State
    """``pending`` when the run stopped it between attempts."""
    attempts: int
    error: str | None
    at: dt.datetime


@dataclass(frozen=True, slots=True)
class _Job:
    id: str
    """The delivery: ``N-<card>-webhook``."""
    notice: str
    """The notice: ``N-<card>``, sent as ``X-Barid-Notice``."""
    body: bytes


def _attempt(hook: Webhook, job: _Job) -> tuple[Literal["sent", "retry", "failed"], str | None]:
    """One POST of ``job``: sent, worth another try (with why), or failed for good (with why)."""
    import http.client  # noqa: PLC0415 - only a run with a webhook loads the HTTP client
    import urllib.error  # noqa: PLC0415
    import urllib.request  # noqa: PLC0415

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *_: Any, **__: Any) -> None:
            return None

    handlers: list[urllib.request.BaseHandler] = [_NoRedirect()]
    if hook.loopback:
        handlers.append(urllib.request.ProxyHandler({}))  # this machine is never reached by a proxy
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "User-Agent": f"barid-notices/{FORMAT}",
        NOTICE_HEADER: job.notice,
    }
    if hook.secret is not None:
        headers[SIGNATURE_HEADER] = sign(hook.secret, job.body)
    # webhook() let through only https, or http to this machine.
    request = urllib.request.Request(hook.url, data=job.body, headers=headers, method="POST")  # noqa: S310
    try:
        with urllib.request.build_opener(*handlers).open(request, timeout=hook.timeout_s) as answer:
            answer.read(1024)
            status = int(answer.status)
    except urllib.error.HTTPError as exc:  # any answer but 2xx, a redirect included
        status = int(exc.code)
        exc.close()
    except OSError as exc:  # URLError, a timeout, a refused or reset connection
        reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
        if isinstance(reason, TimeoutError):
            return "retry", f"no answer within {hook.timeout_s:g} s"
        return "retry", f"could not reach the receiver: {reason}"
    except http.client.HTTPException as exc:  # an answer cut short, or not HTTP at all
        return "retry", f"the receiver's answer was not HTTP ({type(exc).__name__})"
    if 200 <= status < 300:
        return "sent", None
    if 300 <= status < 400:
        return "failed", f"HTTP {status}: redirects are not followed"
    return ("retry" if status in _RETRIED else "failed"), f"HTTP {status}"


class Sender:
    """Posts webhook notices on a thread of its own; the live run collects the outcomes."""

    def __init__(self, hook: Webhook, *, now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC)):
        self.hook = hook
        self._now = now
        self._jobs: queue.Queue[_Job | None] = queue.Queue()
        self._outcomes: queue.Queue[Outcome] = queue.Queue()
        self._stopping = threading.Event()
        self._thread = threading.Thread(target=self._work, name="barid-notices", daemon=True)
        self._thread.start()

    def submit(self, job: _Job) -> None:
        self._jobs.put(job)

    def outcomes(self) -> list[Outcome]:
        """Every outcome since the last call, without waiting."""
        found: list[Outcome] = []
        while True:
            try:
                found.append(self._outcomes.get_nowait())
            except queue.Empty:
                return found

    def close(self) -> list[Outcome]:
        """Let what is in hand finish within ``drain_s``, then stop; returns the last outcomes.

        A notice the drain did not reach stays pending in the graph, and the next run sends it.
        """
        self._jobs.put(None)
        self._thread.join(self.hook.drain_s)
        if self._thread.is_alive():
            self.stop()  # no more retries; an attempt in flight ends within its timeout
            self._thread.join(min(self.hook.timeout_s, 1.0))
        return self.outcomes()

    def stop(self) -> None:
        """Stop at once: no new attempt starts, and what is queued stays pending."""
        self._stopping.set()
        self._jobs.put(None)

    def _work(self) -> None:
        while (job := self._jobs.get()) is not None:
            if self._stopping.is_set():
                return
            try:
                outcome = self._deliver(job)
            except Exception as exc:  # a fault in sending ends this notice, never the thread
                outcome = Outcome(job.id, "failed", 1, f"{type(exc).__name__}: {exc}", self._now())
            self._outcomes.put(outcome)

    def _deliver(self, job: _Job) -> Outcome:
        error: str | None = None
        for attempt in range(1, self.hook.attempts + 1):
            if attempt > 1 and self._stopping.wait(self.hook.backoff_s * 2 ** (attempt - 2)):
                return Outcome(job.id, "pending", attempt - 1, error, self._now())
            verdict, error = _attempt(self.hook, job)
            if verdict != "retry":
                return Outcome(job.id, verdict, attempt, error, self._now())
        return Outcome(job.id, "failed", self.hook.attempts, error, self._now())


# --- the notice -----------------------------------------------------------------------------------


def notice_id(card: str) -> str:
    return f"N-{card}"


def delivery_id(card: str, channel: Channel) -> str:
    return f"N-{card}-{channel}"


@dataclass(frozen=True, slots=True)
class Posted:
    """A notice this run posted, as the run's summary prints it."""

    id: str
    card: str
    text: str
    channels: tuple[tuple[Channel, State], ...]


def _when(text: object) -> dt.datetime | None:
    return None if text is None else dt.datetime.fromisoformat(str(text).split("[", 1)[0])


def _kwh(kwh: float) -> str:
    """Whole kWh with thousands separators; one decimal below ten, where a whole number would mislead."""
    return f"{kwh:,.0f}" if abs(kwh) >= 10 else f"{kwh:.1f}"


def _day_and_time(at: dt.datetime) -> str:
    return f"{at:%a} {at.day} {at:%b %H:%M}"


def render(card: Mapping[str, Any], *, posted: dt.datetime, tz: str, home: str) -> dict[str, Any]:
    """The notice of one card, as every channel carries it.

    ``card`` is a row of the due-card read; ``posted`` the twin's clock when it posted the card;
    ``home`` the app's page that lists the site's cards (``today``, or a hotel's ``tonight``).
    """
    zone = ZoneInfo(tz)
    since = _when(card["since"])
    since_local = None if since is None else since.astimezone(zone)
    kwh = None if card["kwh"] is None else float(card["kwh"])
    basis = str(card["basis"] or "none")
    simulated = bool(card["simulated"])
    link = f"#/{home}?card={card['card']}"
    title, where = str(card["title"] or card["card"]), str(card["place"] or card["site"] or "the site")
    if kwh is not None and basis != "none":
        period = f", {card['period']}" if card["period"] else ""
        label = f"{basis}, simulated" if simulated else basis
        stake = f"About {_kwh(kwh)} kWh of electricity at stake{period} ({label})."
    else:
        stake = "No kWh estimate yet" + (" (simulated data)." if simulated else ".")
    started = "" if since_local is None else f", since {_day_and_time(since_local)}"
    place = "" if where.casefold() in title.casefold() else f" ({where})"  # a title names its place
    return {
        "v": FORMAT,
        "kind": "needs_you",
        "id": notice_id(str(card["card"])),
        "card": str(card["card"]),
        "site": card["site"],
        "title": title,
        "where": where,
        "since": None if since_local is None else since_local.isoformat(),
        "posted": posted.astimezone(zone).isoformat(),
        "kwh": kwh,
        "kwh_basis": basis,
        "kwh_period": card["period"],
        "kwh_note": card["note"],
        "simulated": simulated,
        "link": link,
        "text": f"Needs you: {title}{place}{started}. {stake} Open {link}",
    }


def encode(notice: Mapping[str, Any]) -> bytes:
    """The notice's bytes: canonical JSON on one line, as the file, the graph and the webhook carry it."""
    return json.dumps(notice, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


# --- the graph ------------------------------------------------------------------------------------

_DUE = f"""
UNWIND $cards AS wanted
MATCH (c:{Label.INBOX_ITEM} {{id: wanted}})
WHERE c.state = 'new'
RETURN c.id AS card, c.rank AS rank, c.title AS title, coalesce(c.place, c.building, c.site) AS place,
       c.site AS site, coalesce(c.simulated, false) AS simulated, c.value_kwh AS kwh,
       c.value_basis AS basis, c.value_period AS period, c.value_note AS note,
       toString(head(COLLECT {{
         MATCH (c)-[:{Rel.RAISED_FOR}|{Rel.COVERS}]->(f:{Label.FINDING})
         WITH coalesce(f.first_seen, f.`from`) AS since WHERE since IS NOT NULL
         RETURN since ORDER BY since LIMIT 1 }})) AS since,
       toString(head(COLLECT {{
         MATCH (c)-[:{Rel.RAISED_FOR}|{Rel.COVERS}]->(f:{Label.FINDING})
         WITH coalesce(f.last_seen, f.`to`, f.first_seen, f.`from`) AS seen WHERE seen IS NOT NULL
         RETURN seen ORDER BY seen DESC LIMIT 1 }})) AS seen
ORDER BY rank, card
LIMIT 10000
"""
"""Of the cards just posted, the ones that need a person, with what their notice says."""

_RECORD = f"""
UNWIND $rows AS r
MATCH (c:{Label.INBOX_ITEM} {{id: r.card}})
MERGE (n:{Label.NOTICE} {{id: r.id}})
  ON CREATE SET n:{Label.ADDRESSABLE}, n.primary_label = '{Label.NOTICE}', n.channel = r.channel,
                n.state = r.state, n.receiver = r.receiver, n.body_json = r.body,
                n.posted_at = datetime(r.posted_at), n.attempts = r.attempts, n.error = r.error,
                n.sent_at = CASE WHEN r.sent_at IS NULL THEN null ELSE datetime(r.sent_at) END
MERGE (n)-[:{Rel.NOTICE_OF}]->(c)
RETURN n.id AS id, c.id AS card, n.channel AS channel, n.state AS state, n.body_json AS body
"""
"""One node per card and channel; a node already there (a derive posted again after a crash) is kept."""

_SETTLE = f"""
UNWIND $rows AS r
MATCH (n:{Label.NOTICE} {{id: r.id}})
WHERE n.state = 'pending'
SET n.state = r.state,
    n.attempts = n.attempts + r.attempts,
    n.error = r.error,
    n.sent_at = CASE WHEN r.state = 'sent' THEN datetime(r.at) ELSE n.sent_at END
"""

_PENDING = f"""
MATCH (n:{Label.NOTICE} {{state: 'pending'}})-[:{Rel.NOTICE_OF}]->(c:{Label.INBOX_ITEM})
RETURN n.id AS id, n.channel AS channel, n.body_json AS body, c.id AS card
ORDER BY id
LIMIT 10000
"""

_COUNTS = f"""
MATCH (n:{Label.NOTICE})
RETURN n.channel AS channel, n.state AS state, count(n) AS notices
ORDER BY channel, state
LIMIT 20
"""


def notice_counts(db: relate.Connection) -> list[dict[str, Any]]:
    """How many notices each channel has sent, failed and still has pending."""
    return [dict(row) for row in db.execute(_COUNTS).fetchall()]


# --- the notices file -----------------------------------------------------------------------------


class _File:
    """``notices.jsonl``: one notice per line, each appended whole and synced."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.ids: set[str] = set()

    def open(self) -> None:
        """Drop a line a crash cut short, then read which notices the file holds.

        A line that is not a notice (the file edited by hand) is skipped with a warning: the file
        is a record for people, and it never stops the live twin.
        """
        if not self.path.is_file():
            return
        data = self.path.read_bytes()
        whole = data[: data.rfind(b"\n") + 1]
        if whole != data:
            with self.path.open("r+b") as handle:
                handle.truncate(len(whole))
                os.fsync(handle.fileno())
        for number, line in enumerate(whole.splitlines(), start=1):
            try:
                self.ids.add(str(json.loads(line)["id"]))
            except (ValueError, TypeError, KeyError):
                log("notice.file_line_skipped", level="warning", file=str(self.path), line=number)

    def append(self, bodies: Sequence[bytes]) -> None:
        new = not self.path.exists()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("ab") as handle:
            handle.write(b"".join(body + b"\n" for body in bodies))
            handle.flush()
            os.fsync(handle.fileno())
        if new:  # the folder's entry for the file, so the file itself survives a power cut
            folder = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(folder)
            finally:
                os.close(folder)


# --- one live run's notices -----------------------------------------------------------------------


class Notices:
    """The notices of one live run: which cards are due, the file, the webhook, and the graph's record.

    Everything here runs on the live run's one writer thread; only :class:`Sender` posts on its own.
    """

    def __init__(
        self,
        db: relate.Connection,
        folder: Path,
        *,
        tz: str,
        live_from: dt.datetime,
        home: str = "today",
        hook: Webhook | None = None,
        now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
    ) -> None:
        self._db, self._tz, self._live_from, self._home, self._now = db, tz, live_from, home, now
        self.file = _File(folder / FILE)
        self.hook = hook
        self.posted: list[Posted] = []
        """The notices this run posted, in order, each channel's state as last recorded."""
        self._sender: Sender | None = None
        self._outbox: list[_Job] = []
        self._queued: set[str] = set()

    def resume(self) -> int:
        """Repair the file, and queue the webhook notices an earlier run left pending; returns how many."""
        self.file.open()
        if self.hook is None:
            return 0
        for r in self._db.execute(_PENDING).fetchall():
            if r["channel"] == "webhook":
                self._queue(str(r["id"]), str(r["card"]), str(r["body"]))
        return len(self._outbox)

    def post(self, cards: Sequence[str], until: dt.datetime) -> list[Posted]:
        """Record the notices of ``cards``, which a derive just posted with the twin's clock at ``until``.

        The derive calls it once those cards' transaction has committed and before the ledger
        records them (:class:`~barid.live.rules.Deriver`). It writes the file and the nodes; the
        webhook is handed its notices by :meth:`send`, once the derive has committed.
        """
        due = [
            dict(row)
            for row in self._db.execute(_DUE, {"cards": list(cards)}).fetchall()
            if (seen := _when(row["seen"])) is None or seen >= self._live_from
        ]
        if not due:
            return []
        bodies = {
            str(row["card"]): encode(render(row, posted=until, tz=self._tz, home=self._home)) for row in due
        }
        filed = self._write_file(bodies)
        at = self._now()
        channels_now: list[tuple[Channel, str | None]] = [("file", filed)]
        if self.hook is not None:
            channels_now.append(("webhook", None))
        rows = [
            self._row(card, channel, body=body, until=until, error=error, at=at)
            for channel, error in channels_now
            for card, body in bodies.items()
        ]
        with transaction(self._db):
            recorded = [dict(r) for r in self._db.execute(_RECORD, {"rows": rows}).fetchall()]
        channels: dict[str, list[tuple[Channel, State]]] = {}
        for r in recorded:
            channels.setdefault(str(r["card"]), []).append((r["channel"], r["state"]))
            if r["channel"] == "webhook" and r["state"] == "pending":
                self._queue(str(r["id"]), str(r["card"]), str(r["body"]))
        posted = [
            Posted(notice_id(card), card, str(json.loads(body)["text"]), tuple(sorted(channels[card])))
            for card, body in bodies.items()
        ]
        for notice in posted:
            log("notice.posted", notice=notice.id, card=notice.card, channels=dict(notice.channels))
        self.posted += posted
        return posted

    def send(self) -> None:
        """Hand the webhook the notices recorded so far; returns at once."""
        if self.hook is None or not self._outbox:
            return
        if self._sender is None:
            self._sender = Sender(self.hook, now=self._now)
        for job in self._outbox:
            self._sender.submit(job)
        self._outbox = []

    def settle(self) -> int:
        """Record the outcomes the webhook has reached so far; returns how many."""
        return 0 if self._sender is None else self._record(self._sender.outcomes())

    def close(self) -> int:
        """At the end of a run: send what is due, give it ``drain_s`` to finish, record the outcomes."""
        self.send()
        sender, self._sender = self._sender, None
        return 0 if sender is None else self._record(sender.close())

    def stop(self) -> None:
        """Stop the webhook without waiting (the run is failing); what it held stays pending."""
        sender, self._sender = self._sender, None
        if sender is not None:
            sender.stop()

    # --- inside ---------------------------------------------------------------------------------

    def _queue(self, delivery: str, card: str, body: str) -> None:
        if delivery not in self._queued:
            self._queued.add(delivery)
            self._outbox.append(_Job(delivery, notice_id(card), body.encode()))

    def _write_file(self, bodies: Mapping[str, bytes]) -> str | None:
        """Append the notices the file does not hold yet; the error, or None once they are on disk."""
        fresh = {notice_id(card): body for card, body in bodies.items()}
        fresh = {notice: body for notice, body in fresh.items() if notice not in self.file.ids}
        if not fresh:
            return None
        try:
            self.file.append(list(fresh.values()))
        except OSError as exc:
            log("notice.file_failed", level="warning", file=str(self.file.path), error=str(exc))
            return f"could not write {FILE}: {exc.strerror or exc}"
        self.file.ids |= set(fresh)
        return None

    def _row(
        self,
        card: str,
        channel: Channel,
        *,
        body: bytes,
        until: dt.datetime,
        error: str | None,
        at: dt.datetime,
    ) -> dict[str, Any]:
        """A node's first state: the file's is settled as it is written, the webhook's is pending."""
        state: State = "pending" if channel == "webhook" else ("failed" if error else "sent")
        return {
            "id": delivery_id(card, channel),
            "card": card,
            "channel": channel,
            "state": state,
            "receiver": self.hook.receiver if channel == "webhook" and self.hook else FILE,
            "body": body.decode(),
            "posted_at": stamp(until, self._tz),
            "attempts": 0 if state == "pending" else 1,
            "error": error,
            "sent_at": at.astimezone(dt.UTC).isoformat() if state == "sent" else None,
        }

    def _record(self, outcomes: Sequence[Outcome]) -> int:
        if not outcomes:
            return 0
        rows = [
            {
                "id": o.id,
                "state": o.state,
                "attempts": o.attempts,
                "error": o.error,
                "at": o.at.astimezone(dt.UTC).isoformat(),
            }
            for o in outcomes
        ]
        with transaction(self._db):
            self._db.execute(_SETTLE, {"rows": rows}).consume()
        for o in outcomes:
            log(
                f"notice.{o.state}",
                level="warning" if o.state == "failed" else "info",
                delivery=o.id,
                attempts=o.attempts,
                error=o.error,
            )
        settled = {o.id: o.state for o in outcomes}
        self.posted = [
            replace(p, channels=tuple((c, settled.get(delivery_id(p.card, c), s)) for c, s in p.channels))
            for p in self.posted
        ]
        return len(outcomes)
