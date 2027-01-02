"""Bounded, offline exact-cosine retrieval reference.

Caller-declared evidence only: no authentication, rights verification, persistence,
production admission, network, embeddings inference or source writes. Use fictional
fixtures. A similarity score never establishes truth or authorization.
"""
import hashlib
import json
import math
import re

MAX_RECORDS = 4096
MAX_DIMENSIONS = 2048
IDENT = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
HASH = re.compile(r"^[0-9a-f]{64}$")
SCOPE = ("tenant", "vertical", "purpose", "source_revision", "embedding_revision")
KEYS = set(SCOPE) | {"id", "content_sha256", "receipt_sha256", "state", "rights",
                     "expires_at", "kind", "vector"}


def _id(value):
    return isinstance(value, str) and IDENT.fullmatch(value) is not None


def _vector(value, dimensions):
    if not isinstance(value, (list, tuple)) or len(value) != dimensions:
        return None
    if any(type(x) not in (int, float) for x in value):
        return None
    try:
        vals = [float(x) for x in value]
        if not all(math.isfinite(x) for x in vals):
            return None
        scale = max(map(abs, vals))
        if not scale:
            return None
        vals = [x / scale for x in vals]
        norm = math.sqrt(math.fsum(x*x for x in vals))
        return tuple(x / norm for x in vals)
    except (OverflowError, ValueError, ZeroDivisionError):
        return None


def search_reference(rows, query, scope, *, now, k=5):
    """Return a deterministic offline projection of caller-declared metadata."""
    result = {"state": "INVALID", "authority": "NONE", "production_admission": "NOT_EVALUATED",
              "evidence": "CALLER_DECLARED", "results": [], "refused_count": 0}
    if (not isinstance(scope, dict) or set(scope) != set(SCOPE)
            or not all(_id(scope[x]) for x in SCOPE)
            or type(now) is not int or now < 0 or type(k) is not int or not 1 <= k <= 100
            or not isinstance(query, (list, tuple)) or not 1 <= len(query) <= MAX_DIMENSIONS
            or not isinstance(rows, (list, tuple)) or len(rows) > MAX_RECORDS):
        return result
    q = _vector(query, len(query))
    if q is None:
        return result
    seen = set()
    ranked = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != KEYS or not _id(row.get("id")):
            result["refused_count"] += 1
            continue
        rid = row["id"]
        if rid in seen:
            return {**result, "reason": "DUPLICATE_RECORD_ID", "results": []}
        seen.add(rid)
        if (any(row[x] != scope[x] for x in SCOPE)
                or row["state"] != "VERIFIED" or row["rights"] is not True
                or row["kind"] != "organization"
                or type(row["expires_at"]) is not int or row["expires_at"] <= now
                or any(not isinstance(row[x], str) or not HASH.fullmatch(row[x])
                       for x in ("content_sha256", "receipt_sha256"))):
            result["refused_count"] += 1
            continue
        v = _vector(row["vector"], len(q))
        if v is None:
            result["refused_count"] += 1
            continue
        score = max(-1.0, min(1.0, math.fsum(a*b for a,b in zip(q,v))))
        ranked.append({"id": rid, "similarity": score,
                       "content_sha256": row["content_sha256"],
                       "receipt_sha256": row["receipt_sha256"]})
    result["state"] = "EVALUATED_OFFLINE"
    result["results"] = sorted(ranked, key=lambda r: (-r["similarity"], r["id"]))[:k]
    result["projection_sha256"] = hashlib.sha256(
        json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()
    return result
