"""Hash chained audit entries for controller decisions.

Each entry binds its kind, subject and detail to the previous entry
hash, so a rewritten history fails verification at the first change.
"""

import hashlib
import json

GENESIS = "0" * 64


def _entry_hash(previous, kind, subject, detail, epoch):
    material = json.dumps(
        {
            "previous": previous,
            "kind": kind,
            "subject": subject,
            "detail": detail,
            "epoch": int(epoch),},
        sort_keys=True,
        separators=(",", ":"),)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


class AuditLog:
    """Append only decision log with chain verification."""

    def __init__(self):
        self._entries = []

    def append(self, kind, subject, detail, epoch):
        """Append one entry and return its record."""
        previous = self._entries[-1]["entry_hash"] if self._entries else GENESIS
        entry = {
            "sequence": len(self._entries) + 1,
            "kind": str(kind),
            "subject": str(subject),
            "detail": str(detail),
            "epoch": int(epoch),
            "previous_hash": previous,
            "entry_hash": _entry_hash(previous, kind, subject, detail, epoch),}
        self._entries.append(entry)
        return dict(entry)

    def verify_chain(self):
        """True when every entry hash recomputes from its predecessor."""
        previous = GENESIS
        for entry in self._entries:
            if entry["previous_hash"] != previous:
                return False
            expected = _entry_hash(
                previous,
                entry["kind"],
                entry["subject"],
                entry["detail"],
                entry["epoch"],)
            if entry["entry_hash"] != expected:
                return False
            previous = entry["entry_hash"]
        return True

    def entries_for(self, subject):
        """Entries recorded against one subject, in order."""
        return [dict(e) for e in self._entries if e["subject"] == subject]

    def latest(self):
        """Most recent entry copy, or None before any append."""
        return dict(self._entries[-1]) if self._entries else None

    def summary(self):
        """Entry counts by kind with chain state."""
        kinds = {}
        for entry in self._entries:
            kinds[entry["kind"]] = kinds.get(entry["kind"], 0) + 1
        return {
            "entries": len(self._entries),
            "kinds": dict(sorted(kinds.items())),
            "chain_valid": self.verify_chain(),
            "head_hash": self._entries[-1]["entry_hash"] if self._entries else GENESIS,}

    def __len__(self):
        return len(self._entries)
