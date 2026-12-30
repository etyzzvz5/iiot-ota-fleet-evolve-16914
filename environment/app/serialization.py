"""Canonical encodings for fleet records and manifests.

One canonical JSON form backs digests, audit entries and cache values,
so equal records always encode to equal bytes across processes.
"""

import csv
import hashlib
import io
import json

from environment.app.models import GatewayRecord


def canonical_json(payload):
    """Sorted key compact JSON encoding of a payload."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def digest_payload(payload):
    """SHA-256 hex digest of the canonical payload encoding."""
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def encode_gateway(gateway):
    """Canonical JSON line for one gateway mapping."""
    return canonical_json(GatewayRecord.from_mapping(gateway).to_dict())


def decode_gateway(text):
    """Parse a canonical gateway line back into a mapping."""
    return GatewayRecord.from_mapping(json.loads(text)).to_dict()


def encode_gateways(gateways):
    """Newline joined canonical gateway lines."""
    return "\n".join(encode_gateway(gateway) for gateway in gateways)


def decode_gateways(text):
    """Parse newline joined gateway lines into mappings."""
    return [decode_gateway(line) for line in text.splitlines() if line.strip()]


def gateway_digest(gateways):
    """Digest over the ordered gateway record list."""
    return digest_payload([GatewayRecord.from_mapping(g).to_dict() for g in gateways])


def csv_line(values):
    """One CSV row with standard quoting."""
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="").writerow(list(values))
    return buffer.getvalue()


def parse_csv_line(text):
    """Parse one CSV row into a list of strings."""
    return next(csv.reader(io.StringIO(text)))


def manifest_fingerprint(manifest, signature_hex):
    """Short operator fingerprint binding a manifest to its signature."""
    material = canonical_json(manifest) + ":" + str(signature_hex)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]
