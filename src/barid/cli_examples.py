"""One example per command, shown at the foot of ``barid <command> -h``.

The table lives here, beside the command tree's root, so a stage's own file does not have to
repeat the program name; ``tests/test_cli.py`` fails for a command that has no entry.
"""

from __future__ import annotations

from typing import Any

__all__ = ["EXAMPLES", "apply_examples"]

_INBOX = {
    "list": "barid inbox list --store stores/qa-doh-campus.rl --json",
    "approve": "barid inbox approve CARD_ID --store stores/work/campus --role facility-manager --preview",
    "dismiss": "barid inbox dismiss CARD_ID --store stores/work/campus --reason-code duplicate --preview",
    "withdraw": "barid inbox withdraw CARD_ID --store stores/work/campus --reason 'wrong room' --preview",
    "note": "barid inbox note CARD_ID --store stores/work/campus --reason 'valve replaced' --preview",
    "retract": "barid inbox retract NOTE_ID --store stores/work/campus --reason 'done' --preview",
    "apply": "barid inbox apply command.json --store stores/work/campus --preview",
}
_AUDIT = {
    "decisions": "barid audit decisions",
    "pack": "barid audit pack qa-doh-campus",
    "verify": "barid audit verify",
}

EXAMPLES: dict[str, str] = {
    "barid export": "barid export stores/qa-doh-campus.rl --out web/public/data/qa-doh-campus",
    "barid data list": "barid data list",
    "barid data fetch": "barid data fetch D001",
    "barid data verify": "barid data verify --all --quick",
    "barid twin weather": "barid twin weather",
    "barid twin simulate": "barid twin simulate",
    "barid twin placebo": "barid twin placebo",
    "barid twin brick-classes": "barid twin brick-classes",
    "barid twin brick-export": "barid twin brick-export model.ttl --building campus --out brick.json",
    "barid stores build": "barid stores build qa-doh-campus",
    "barid stores list": "barid stores list",
    "barid stores fingerprint": "barid stores fingerprint --check --json",
    "barid stores reproduce": "barid stores reproduce qa-doh-campus-2025",
    "barid stores serve": "barid stores serve qa-doh-portfolio",
    "barid stores push": "barid stores push --to .env.aura",
    "barid onboard brick": "barid onboard brick model.ttl --building annex",
    "barid onboard hotel": "barid onboard hotel rooms.csv --events bookings.csv",
    "barid notebook": "barid notebook qa-doh-campus --out build/notebook",
    "barid notebook-import": "barid notebook-import build/notebook/LH --into stores/work/campus",
    "barid fdd run": "barid fdd run --store stores/qa-doh-campus.rl --write",
    "barid fdd evaluate": "barid fdd evaluate",
    "barid fdd campus": "barid fdd campus",
    "barid fdd hotel": "barid fdd hotel",
    "barid fdd brick-coverage": "barid fdd brick-coverage",
    "barid mv bdg2-quality": "barid mv bdg2-quality",
    "barid mv calibrate": "barid mv calibrate",
    "barid mv placebo": "barid mv placebo",
    "barid mv verify": "barid mv verify --intervention I1",
    "barid federated build-stores": "barid federated build-stores",
    "barid federated run": "barid federated run",
    "barid federated report": "barid federated report",
    "barid federated finish": "barid federated finish",
    "barid agent ask": "barid agent ask 'Which chiller wastes the most electricity?'",
    "barid agent replay": "barid agent replay s1",
    "barid agent demo": "barid agent demo",
    "barid agent approve": "barid agent approve JUDGMENT_ID --store stores/work/campus --by facility-manager",
    "barid agent findings": "barid agent findings s1",
    "barid agent grade": "barid agent grade --store stores/work/campus",
    "barid agent ledger": "barid agent ledger",
    "barid agent record": "barid agent record --only s1",
    "barid agent accept": "barid agent accept --only s1",
    "barid agent ship-ledger": "barid agent ship-ledger",
    "barid agent eval": "barid agent eval",
    "barid live publish": "barid live publish --replay stream.jsonl",
    "barid live run": "barid live run --replay stream.jsonl",
    "barid live command": "barid live command command.json",
    "barid live status": "barid live status",
    "barid live demo": "barid live demo",
    **{
        f"barid agent inbox {name}": text.replace("barid inbox", "barid agent inbox")
        for name, text in _INBOX.items()
    },
    **{f"barid inbox {name}": text for name, text in _INBOX.items()},
    **{
        f"barid agent audit {name}": text.replace("barid audit", "barid agent audit")
        for name, text in _AUDIT.items()
    },
    **{f"barid audit {name}": text for name, text in _AUDIT.items()},
}


def apply_examples(group: Any, path: str) -> None:
    """Set the epilog of ``group`` and of every command under it that has none and has an entry."""
    if not group.epilog and path in EXAMPLES:
        group.epilog = f"Example: {EXAMPLES[path]}"
    for name, command in (getattr(group, "commands", None) or {}).items():
        apply_examples(command, f"{path} {name}")
