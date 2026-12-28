"""Append-only, SHA-256 hash-chained human engineering review log.

Purpose:
    Captures engineer sign-off decisions (`approve`, `reject`, `reprocess`,
    `override`, `correct`, `ack`) in `output/audit_log.jsonl`. Each entry
    embeds the SHA-256 hash of the previous entry so any post-hoc edit or
    deletion breaks the chain and is caught by `verify_chain()`.

Usage:
    python -m src.review approve P1_Pier --reviewer "A. Kumar" --reason "Checked on site"
    Actions: approve | reject | reprocess | override | correct | ack
"""
import argparse
import datetime as dt
import hashlib
import json

from . import config as cfg

ACTIONS = ("approve", "reject", "reprocess", "override", "correct", "ack")
# Actions that modify, contest, or trigger rework require a written justification
REASON_REQUIRED = ("reject", "override", "reprocess", "correct")


def _entry_hash(body):
    """Compute a canonical SHA-256 digest of a log entry dict excluding its own `hash` field."""
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def read(path=None):
    """Read all entries from the JSONL audit log, returning `[]` if the file does not exist."""
    path = path or cfg.OUT / "audit_log.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def record(action, element, reviewer, reason="", value=None, path=None):
    """Validate and append a new hash-chained review entry to the audit log."""
    path = path or cfg.OUT / "audit_log.jsonl"
    if action not in ACTIONS or not reviewer.strip():
        raise ValueError("Valid action and reviewer name are required")
    if action in REASON_REQUIRED and not reason.strip():
        raise ValueError(f"{action} requires a reason")

    log = read(path)
    entry = dict(
        seq=len(log) + 1,
        time=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        action=action,
        element=element,
        reviewer=reviewer,
        reason=reason,
        value=value,
        previous_hash=log[-1]["hash"] if log else "",
    )
    entry["hash"] = _entry_hash(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(entry) + "\n")
    return entry


def verify_chain(path=None):
    """Return True iff every entry's `previous_hash` and SHA-256 digest verify intact."""
    prev = ""
    for entry in read(path):
        body = {k: v for k, v in entry.items() if k != "hash"}
        if entry["previous_hash"] != prev or _entry_hash(body) != entry["hash"]:
            return False
        prev = entry["hash"]
    return True


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=ACTIONS)
    ap.add_argument("element")
    ap.add_argument("--reviewer", required=True)
    ap.add_argument("--reason", default="")
    ap.add_argument("--value", help="Optional override value (used with 'override')")
    args = ap.parse_args()

    known = json.loads((cfg.OUT / "deviation_metrics.json").read_text())["elements"]
    if args.element not in known:
        ap.error("Unknown element ID")
    print(record(args.action, args.element, args.reviewer, args.reason, args.value))
    print("Run `python -m src.cli` again to refresh the workbook.")
