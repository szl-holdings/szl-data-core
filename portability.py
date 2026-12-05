# SPDX-License-Identifier: Apache-2.0
# © 2026 SZL Holdings · Stephen P. Lutar · ORCID 0009-0001-0110-4173
"""Portability chain over recorded data-core receipt runs (FA4/TK lane).

Doctrine (inherits the kernel's honesty box: readback-or-it-didn't-happen,
MEASURED != PASS, fail closed, no third-party services):
- FAIL-CLOSED. Every structural doubt is a typed ChainError with a stable
  code, or an honest kernel refusal recorded verbatim; nothing is waived.
- PARITY IS COMPUTED, NEVER ASSERTED. A record carries no report parameter:
  the recorded report is produced by RUNNING the data-core kernel itself
  (DataCore over a private throwaway SQLite store), and every verification
  re-runs the kernel and compares canonical bytes. Every outcome the
  kernel honestly produces is valid recorded evidence: a MEASURED run
  (any length, including the honest empty run whose fresh store receipts
  0 rows), every fail-closed verdict (MISSING / SNAPSHOT_SHA_MISMATCH /
  ENTITY_MISMATCH) and every RUN_REFUSED refusal are first-class;
  reproducing the same outcome is a parity PASS. No manufactured green:
  a fail-closed verdict or refusal is recorded as exactly that, never
  upgraded.
- HONEST VERDICTS ARE EVIDENCE. verify_entity on a missing row returns
  {"verified": false, "reason": "MISSING"}; verify_snapshot on a tampered
  snapshot returns SNAPSHOT_SHA_MISMATCH / ENTITY_MISMATCH. The mismatch
  fixtures record those verdicts verbatim through the kernel's own
  readback path. Nothing is cleaned, coerced, or hidden.
- DETERMINISTIC PROJECTION. The kernel's receipts carry a created_at
  wall-clock column and its snapshots carry an exported_at wall-clock
  header; both are un-hashed metadata (never authenticated time), so the
  record projection omits exactly those two fields and keeps everything
  the kernel actually digests: rid, payload_sha256, verified, reason,
  entities, snapshot_sha256, receipts/verified counts. Records therefore
  replay identically offline; the wall-clock never enters canonical
  bytes. Disclosed deliberate difference from the szl-invariants /
  szl-governed-norm pattern (receipt-body projection there): this kernel
  has no hash-linked receipt chain of its own, so the projected surface is
  its per-op results and receipt_stats.
- STDLIB-BOUND KERNEL, DISCLOSED. datacore.py is pure-stdlib (hashlib,
  json, os, sqlite3, time): recording and verifying reports need nothing
  beyond CPython. Parity is a same-environment re-run comparison on a
  private throwaway store; no shared state ever crosses runs.
- PROBE-FREE VERIFICATION. verify_receipts re-renders the bundle and
  re-runs the kernel in-package. No network, no clock, no environment
  probes gate the verdict. The chain is sealed with an honest
  UNSIGNED_HONEST signature line: this module never signs anything, and
  signature material other than UNSIGNED_HONEST fails closed.
- RUN-RELATIVE PATHS. Artifact paths are run-relative POSIX paths.
  Windows backslashes are normalized to "/", drive prefixes and absolute
  paths are refused, traversal components are refused. No Windows path
  ever enters canonical bytes.
- SEQUENCE HONESTY. verify_snapshot replays against the snapshot produced
  by the most recent snapshot_json op in the same run; a record whose
  verify_snapshot has no in-run snapshot is malformed (fail-closed), never
  silently replayed against foreign state.
- HONESTY BOUNDARY (inherited from the kernel): unanchored verification
  checks internal consistency, not complete history, authorship or
  execution; a parity-PASS receipt is NOT proof that any named kernel
  implementation executed, and NO receipt authorizes trust, admission, or
  promotion. production_admission stays NOT_EVALUATED by construction,
  and the estate's governance trust (Lambda) stays Conjecture 1: open and
  untouched by this module and by the kernel it replays. A recorded
  advisory gate pass is NEVER proven trust.
- wall_ms timings are REPORTED, never gating.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
import time

from datacore import DataCore
from datacore import sha256_str

__all__ = [
    "CHAIN_KIND",
    "ChainError",
    "GENESIS",
    "LABELS_HONESTY",
    "LAMBDA_STATUS",
    "PRODUCTION_ADMISSION",
    "RUN_SCHEMA",
    "UNSIGNED_HONEST",
    "build_chain",
    "build_synth_rundir",
    "make_record",
    "normalize_relpath",
    "probe_engines",
    "probe_machine",
    "record_id",
    "replay_record",
    "run_report",
    "strict_load",
    "synth_fixture_set",
    "verify_receipts",
]

CHAIN_KIND = "szl-data-core/portability-chain/v1"
RUN_SCHEMA = "szl.datacore.receipt-run/v1"
PRODUCTION_ADMISSION = "NOT_EVALUATED"
LAMBDA_STATUS = "Conjecture 1 (open) — untouched by this kernel"
UNSIGNED_HONEST = (
    "UNSIGNED_HONEST: sha256 integrity fingerprints, never signatures; "
    "this module never signs"
)

# This module's own chain zero state. The kernel has no genesis constant:
# an honest fresh store simply receipts zero rows. Disclosed, never
# presented as a kernel value.
GENESIS = "0" * 64

SYNTH_SPEC_FLAGS = (
    "clean_run",
    "refused_run",
    "empty_run",
    "mismatch_run",
    "multi_run",
)

LABELS_HONESTY = {
    "labels": {
        "recorded_report": "kernel-computed, embedded verbatim, never a parameter",
        "parity": "recomputed by re-running the kernel on every verify",
        "inputs": "sha256 over strict canonical record bytes, keyed by run-relative POSIX path",
        "self_hash": "sha256 over canonical chain bytes with self_hash blanked",
        "signature": "UNSIGNED_HONEST: this module never signs; anything else fails closed",
        "wall_ms": "reported, never gating",
        "production_admission": "NOT_EVALUATED; no receipt authorizes trust, admission, or promotion",
        "lambda_status": "Conjecture 1 (open) — untouched; no receipt proves or upgrades the estate's governance trust",
    }
}

_SUPPORTED_OPS = (
    "upsert_entity",
    "verify_entity",
    "snapshot_json",
    "verify_snapshot",
    "receipt_stats",
)

_TAMPER_MODES = ("none", "attr", "sha", "attr_fixed_sha", "entities_missing")

# Volatile wall-clock fields the projection must never carry.
_VOLATILE_FIELDS = ("created_at", "exported_at")


class ChainError(Exception):
    """Fail-closed structural error with a stable code."""


def _sha256_hex(data) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(obj) -> bytes:
    """Canonical bytes: sorted keys, tight separators, utf-8, no NaN/Inf."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _strict_canon(obj) -> bytes:
    """Canonical bytes refusing NaN/Infinity and non-JSON values."""
    try:
        json.dumps(obj, allow_nan=False)
    except ValueError as exc:
        raise ChainError("NONFINITE_REFUSED") from exc
    try:
        return canonical(obj)
    except TypeError as exc:
        raise ChainError("CANON_TYPE_REFUSED") from exc


def _bad_constant(name):
    raise ChainError("STRICT_LOAD_NONFINITE")


def strict_load(text):
    """JSON load refusing duplicate keys, NaN and Infinity. Fail-closed."""

    def _no_dupes(pairs):
        seen = set()
        for key, _ in pairs:
            if key in seen:
                raise ChainError("STRICT_LOAD_DUPLICATE_KEY")
            seen.add(key)
        return dict(pairs)

    if not isinstance(text, str):
        raise ChainError("STRICT_LOAD_MALFORMED")
    try:
        return json.loads(text, object_pairs_hook=_no_dupes, parse_constant=_bad_constant)
    except ChainError:
        raise
    except Exception as exc:
        raise ChainError("STRICT_LOAD_MALFORMED") from exc


def normalize_relpath(path) -> str:
    """Run-relative POSIX path; backslashes normalized, drives refused."""
    if not isinstance(path, str) or not path:
        raise ChainError("RELPATH_MALFORMED")
    if ":" in path:
        raise ChainError("RELPATH_DRIVE_PREFIX_REFUSED")
    if path.startswith("/") or path.startswith("\\"):
        raise ChainError("RELPATH_ABSOLUTE_REFUSED")
    norm = path.replace("\\", "/")
    if norm.startswith("/"):
        raise ChainError("RELPATH_ABSOLUTE_REFUSED")
    parts = norm.split("/")
    if ".." in parts:
        raise ChainError("RELPATH_TRAVERSAL_REFUSED")
    if any(part == "" for part in parts):
        raise ChainError("RELPATH_MALFORMED")
    return norm


def _validate_attrs(op, attrs, where):
    """Per-op spec validation. Fail-closed, before any kernel call."""
    if not isinstance(attrs, dict):
        raise ChainError(where + ":OPS_ATTRS_MALFORMED")
    if op == "upsert_entity":
        required = ("kind", "id", "attrs")
    elif op == "verify_entity":
        required = ("kind", "id")
    elif op == "snapshot_json":
        required = ()
    elif op == "verify_snapshot":
        required = ()
    else:  # receipt_stats
        required = ()
    for key in required:
        if key not in attrs:
            raise ChainError(where + ":OP_ATTRS_MISSING:" + key)
    allowed = {
        "upsert_entity": ("kind", "id", "attrs"),
        "verify_entity": ("kind", "id"),
        "snapshot_json": ("kind",),
        "verify_snapshot": ("tamper",),
        "receipt_stats": (),
    }[op]
    for key in attrs:
        if key not in allowed:
            raise ChainError(where + ":OP_ATTRS_UNKNOWN:" + key)
    if op in ("upsert_entity", "verify_entity"):
        for key in ("kind", "id"):
            if not isinstance(attrs.get(key), str) or not attrs[key]:
                raise ChainError(where + ":OP_ATTRS_MALFORMED:" + key)
    if op == "upsert_entity":
        if "attrs" not in attrs or not isinstance(attrs["attrs"], (dict, list, str, int, float, bool, type(None))):
            raise ChainError(where + ":OP_ATTRS_MALFORMED:attrs")
    if op == "snapshot_json":
        if "kind" in attrs and (not isinstance(attrs["kind"], str) or not attrs["kind"]):
            raise ChainError(where + ":OP_ATTRS_MALFORMED:kind")
    if op == "verify_snapshot":
        tamper = attrs.get("tamper", "none")
        if tamper not in _TAMPER_MODES:
            raise ChainError(where + ":OP_TAMPER_MALFORMED")
    return attrs


def _validate_ops(value, where):
    if not isinstance(value, (list, tuple)):
        raise ChainError(where + ":OPS_MALFORMED")
    checked = []
    for entry in value:
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            raise ChainError(where + ":OPS_ENTRY_MALFORMED")
        op, attrs = entry
        if not isinstance(op, str) or op not in _SUPPORTED_OPS:
            raise ChainError(where + ":OPS_ENTRY_MALFORMED")
        _validate_attrs(op, attrs, where)
        checked.append([op, dict(attrs)])
    return checked


def _project_result(op, result):
    """Deterministic projection: drop exactly the wall-clock fields."""
    if op == "snapshot_json":
        return {
            "schema": result["schema"],
            "entities": result["entities"],
            "snapshot_sha256": result["snapshot_sha256"],
        }
    return result


def _apply_tamper(snapshot, tamper, where):
    """Build the snapshot handed to the kernel per tamper mode.

    The tamper modes are fixture controls, not kernel behavior: they
    construct the INPUT honestly (including malformed inputs the kernel
    is expected to refuse), and the kernel's own verdict or refusal is
    recorded verbatim. Nothing here touches the kernel.
    """
    if tamper == "none":
        return snapshot
    tampered = json.loads(json.dumps(snapshot))
    if tamper == "sha":
        tampered["snapshot_sha256"] = GENESIS
        return tampered
    if tamper in ("attr", "attr_fixed_sha"):
        if not tampered["entities"]:
            raise ChainError(where + ":OP_TAMPER_MALFORMED:no_entity")
        tampered["entities"][0]["attrs"]["__tampered__"] = True
        if tamper == "attr_fixed_sha":
            tampered["snapshot_sha256"] = sha256_str(
                json.dumps(tampered["entities"], sort_keys=True)
            )
        return tampered
    if tamper == "entities_missing":
        del tampered["entities"]
        return tampered
    raise ChainError(where + ":OP_TAMPER_MALFORMED")


def run_report(ops):
    """RUN the data-core kernel over an op sequence and return its report.

    The report is whatever the kernel honestly produces: a MEASURED run
    (per-op results projected to their deterministic surface, plus the
    store's own receipt_stats) or a RUN_REFUSED refusal recorded verbatim
    (error type + message + the results measured before the refusal).
    Nothing is coerced, summarized, or upgraded.
    """
    ops = _validate_ops(ops, "RUN")
    with tempfile.TemporaryDirectory(prefix="szl-dc-port-") as tmp:
        core = DataCore(os.path.join(tmp, "run.db"))
        results = []
        refusal = None
        last_snapshot = None
        try:
            for op, attrs in ops:
                if op == "upsert_entity":
                    result = core.upsert_entity(attrs["kind"], attrs["id"], attrs["attrs"])
                elif op == "verify_entity":
                    result = core.verify_entity(attrs["kind"], attrs["id"])
                elif op == "snapshot_json":
                    result = core.snapshot_json(attrs.get("kind"))
                    last_snapshot = result
                elif op == "verify_snapshot":
                    if last_snapshot is None:
                        raise ChainError("RUN:OPS_SEQUENCE_MALFORMED:no_snapshot")
                    tamper = attrs.get("tamper", "none")
                    snapshot = _apply_tamper(last_snapshot, tamper, "RUN")
                    result = core.verify_snapshot(snapshot)
                else:  # receipt_stats
                    result = core.receipt_stats()
                results.append(_project_result(op, result))
        except ChainError:
            core.db.close()
            raise
        except (TypeError, ValueError, KeyError, sqlite3.Error, OSError) as exc:
            refusal = {"error": type(exc).__name__, "detail": str(exc)}
        stats = core.receipt_stats()
        core.db.close()
    report = {
        "schema": RUN_SCHEMA,
        "state": "RUN_REFUSED" if refusal is not None else "MEASURED",
        "results": results,
        "stats": stats,
    }
    if refusal is not None:
        report["error"] = refusal["error"]
        report["detail"] = refusal["detail"]
    return report


def _validate_record_shape(record, where):
    if not isinstance(record, dict):
        raise ChainError(where + ":RECORD_MALFORMED")
    for field in ("relpath", "ops", "recorded_report"):
        if field not in record:
            raise ChainError(where + ":RECORD_MISSING_FIELD:" + field)
    normalize_relpath(record["relpath"])
    _validate_ops(record["ops"], where)
    if not isinstance(record["recorded_report"], dict):
        raise ChainError(where + ":RECORD_REPORT_MALFORMED")


def make_record(relpath, ops):
    """Build a record by RUNNING the kernel. No report parameter."""
    rel = normalize_relpath(relpath)
    checked = _validate_ops(ops, "RECORD")
    return {
        "relpath": rel,
        "ops": checked,
        "recorded_report": run_report(checked),
    }


def record_id(record) -> str:
    """Deterministic record identity: sha256 over strict canonical bytes."""
    _validate_record_shape(record, "RECORD")
    return _sha256_hex(_strict_canon(record))


def replay_record(record):
    """Re-run the kernel in-package and COMPUTE parity. Never trusted."""
    _validate_record_shape(record, "REPLAY")
    replayed = run_report(record["ops"])
    parity = canonical(replayed) == canonical(record["recorded_report"])
    return {"relpath": record["relpath"], "parity": bool(parity), "replayed_report": replayed}


def _validate_spec(spec, where):
    if not isinstance(spec, dict):
        raise ChainError(where + ":SPEC_MALFORMED")
    for flag in SYNTH_SPEC_FLAGS:
        if flag not in spec:
            raise ChainError(where + ":SPEC_MISSING_FLAG:" + flag)
        if not isinstance(spec[flag], bool):
            raise ChainError(where + ":SPEC_FLAG_NOT_BOOL:" + flag)
    for key in spec:
        if key not in SYNTH_SPEC_FLAGS:
            raise ChainError(where + ":SPEC_UNKNOWN_FLAG:" + key)


def build_chain(records, spec, prev=GENESIS):
    """Seal records into an honest unsigned chain."""
    _validate_spec(spec, "BUILD")
    if not isinstance(records, (list, tuple)) or len(records) == 0:
        raise ChainError("BUILD:NO_RECORDS")
    if not isinstance(prev, str) or len(prev) != 64:
        raise ChainError("BUILD:PREV_MALFORMED")
    seen = set()
    inputs = {}
    checked = []
    for record in records:
        _validate_record_shape(record, "BUILD")
        rel = record["relpath"]
        if rel in seen:
            raise ChainError("BUILD:DUPLICATE_RELPATH:" + rel)
        seen.add(rel)
        checked.append(record)
        inputs[rel] = _sha256_hex(_strict_canon(record))
    chain = {
        "kind": CHAIN_KIND,
        "spec": spec,
        "inputs": inputs,
        "records": checked,
        "prev": prev,
        "signature": UNSIGNED_HONEST,
        "production_admission": PRODUCTION_ADMISSION,
        "lambda_status": LAMBDA_STATUS,
        "labels": LABELS_HONESTY["labels"],
        "self_hash": "",
    }
    chain["self_hash"] = _sha256_hex(_strict_canon(chain))
    return chain


def _hash_is_hex64(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def verify_receipts(chain):
    """Fail-closed, probe-free verification: re-render bundle, re-run kernel."""
    t0 = time.monotonic()
    fail_reasons = []

    def verdict(decision):
        return {
            "decision": decision,
            "fail_reasons": fail_reasons,
            "n_audited": n_audited,
            "parity_pass": parity_pass,
            "wall_ms": reported_ms,
            "production_admission": PRODUCTION_ADMISSION,
            "lambda_status": LAMBDA_STATUS,
        }

    n_audited = 0
    parity_pass = 0
    reported_ms = None

    if not isinstance(chain, dict):
        raise ChainError("VERIFY:CHAIN_MALFORMED")
    if chain.get("kind") != CHAIN_KIND:
        raise ChainError("VERIFY:KIND_MISMATCH")
    if chain.get("signature") != UNSIGNED_HONEST:
        fail_reasons.append("SIGNATURE_NOT_UNSIGNED_HONEST")

    spec = chain.get("spec")
    inputs = chain.get("inputs")
    records = chain.get("records")
    prev = chain.get("prev")
    self_hash = chain.get("self_hash")

    spec_ok = True
    try:
        _validate_spec(spec, "VERIFY")
    except ChainError as exc:
        spec_ok = False
        fail_reasons.append(str(exc))
    if not _hash_is_hex64(prev or ""):
        fail_reasons.append("PREV_MALFORMED")
    if not _hash_is_hex64(self_hash or ""):
        fail_reasons.append("SELF_HASH_MALFORMED")

    recomputed = dict(chain) if isinstance(chain, dict) else {}
    if recomputed:
        recomputed["self_hash"] = ""
        try:
            expect = _sha256_hex(_strict_canon(recomputed))
        except ChainError as exc:
            expect = None
            fail_reasons.append("CHAIN_NONFINITE:" + str(exc))
        if expect is not None and self_hash != expect:
            fail_reasons.append("SELF_HASH_MISMATCH")

    if not isinstance(inputs, dict):
        fail_reasons.append("INPUTS_MALFORMED")
    if not isinstance(records, list) or not records:
        fail_reasons.append("RECORDS_MALFORMED")
        records = []

    seen = set()
    for index, record in enumerate(records):
        where = "VERIFY:RECORD[%d]" % index
        try:
            _validate_record_shape(record, where)
        except ChainError as exc:
            fail_reasons.append(str(exc))
            continue
        rel = record["relpath"]
        if rel in seen:
            fail_reasons.append(where + ":DUPLICATE_RELPATH")
            continue
        seen.add(rel)
        n_audited += 1
        try:
            rendered = _sha256_hex(_strict_canon(record))
        except ChainError as exc:
            fail_reasons.append(where + ":NONFINITE:" + str(exc))
            continue
        if not isinstance(inputs, dict) or inputs.get(rel) != rendered:
            fail_reasons.append(where + ":INPUT_HASH_MISMATCH")
            continue
        try:
            outcome = replay_record(record)
        except ChainError as exc:
            fail_reasons.append(where + ":REPLAY:" + str(exc))
            continue
        if outcome["parity"]:
            parity_pass += 1
        else:
            fail_reasons.append(where + ":PARITY_FAIL")

    if spec_ok and isinstance(inputs, dict) and seen:
        for rel in inputs:
            if rel not in seen:
                fail_reasons.append("VERIFY:INPUT_ORPHAN:" + str(rel))

    reported_ms = round((time.monotonic() - t0) * 1000.0, 3)
    decision = "VERIFIED" if not fail_reasons else "REJECTED"
    return verdict(decision)


def _demo_ops():
    return [
        ["upsert_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/szl-kernels", "attrs": {"license": "apache-2.0", "card": True}}],
        ["upsert_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/szl-papers", "attrs": {"license": "apache-2.0", "card": False}}],
        ["verify_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/szl-kernels"}],
        ["verify_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/does-not-exist"}],
        ["snapshot_json", {}],
        ["verify_snapshot", {"tamper": "none"}],
        ["receipt_stats", {}],
    ]


def synth_fixture_set(spec):
    """Deterministic fixtures chosen by bool flags.

    Every fixture is fully offline and signature-free. Honest fail-closed
    verdicts and honest RUN_REFUSED refusals are valid recorded evidence —
    reproducing them is a parity PASS, never a manufactured green. The
    empty_run fixture records the kernel's honest empty run (a fresh
    store, zero rows, receipts 0) verbatim. The mismatch_run fixture
    records the kernel's own tamper-detection verdicts (SNAPSHOT_SHA_
    MISMATCH and ENTITY_MISMATCH) verbatim; the refused_run fixture
    records the kernel's own KeyError refusal on a malformed snapshot.
    """
    _validate_spec(spec, "SYNTH")
    fixtures = []
    if spec["clean_run"]:
        fixtures.append(("clean", _demo_ops()))
    if spec["refused_run"]:
        fixtures.append(
            (
                "refused",
                [
                    ["upsert_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/szl-kernels", "attrs": {"license": "apache-2.0"}}],
                    ["snapshot_json", {}],
                    ["verify_snapshot", {"tamper": "entities_missing"}],
                ],
            )
        )
    if spec["empty_run"]:
        fixtures.append(("empty", []))
    if spec["mismatch_run"]:
        fixtures.append(
            (
                "mismatch",
                [
                    ["upsert_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/szl-kernels", "attrs": {"license": "apache-2.0"}}],
                    ["snapshot_json", {}],
                    ["verify_snapshot", {"tamper": "attr"}],
                    ["verify_snapshot", {"tamper": "attr_fixed_sha"}],
                    ["verify_snapshot", {"tamper": "sha"}],
                ],
            )
        )
    if spec["multi_run"]:
        fixtures.append(("clean-run2", _demo_ops()))
    if not fixtures:
        raise ChainError("SYNTH:NO_FIXTURES_SELECTED")
    return fixtures


def build_synth_rundir(root, spec):
    """Render fixture files under root/runs/<name>/ and return records.

    Returns (records, relpaths). Each fixture's op sequence is rendered as
    strict canonical bytes (the same bytes the record embeds), so replay
    never depends on the filesystem.
    """
    fixtures = synth_fixture_set(spec)
    if not isinstance(root, str) or not root:
        raise ChainError("SYNTH:ROOT_MALFORMED")
    records = []
    relpaths = []
    for name, ops in fixtures:
        rel_ops = "runs/%s/ops.json" % name
        path_ops = os.path.join(root, rel_ops.replace("/", os.sep))
        os.makedirs(os.path.dirname(path_ops), exist_ok=True)
        with open(path_ops, "wb") as handle:
            handle.write(_strict_canon(ops))
        relpaths.append(rel_ops)
        records.append(make_record("runs/%s/receipt.json" % name, ops))
    return records, relpaths


def probe_engines():
    """MEASURE the kernel's own deterministic controls c1-c10.

    Probes are measurements, not assertions of quality: each control
    reports ok honestly. Every probe is offline. c5 inspects the chain's
    in-process records directly; that access is part of the measurement,
    disclosed here.
    """
    probes = []

    def measure(pid, fn):
        try:
            ok, detail = fn()
        except Exception as exc:  # noqa: BLE001 - probe must never crash the bundle
            ok, detail = False, "EXC:" + type(exc).__name__
        probes.append({"probe": pid, "ok": bool(ok), "detail": str(detail)})

    def _c1():
        one = run_report(_demo_ops())
        two = run_report(_demo_ops())
        return canonical(one) == canonical(two), "run_determinism"

    def _c2():
        ops = [["upsert_entity", {"kind": "k", "id": "i", "attrs": {"a": 1}}]]
        rep = run_report(ops)
        payload = json.dumps({"kind": "k", "id": "i", "attrs": {"a": 1}}, sort_keys=True)
        return rep["results"][0]["payload_sha256"] == sha256_str(payload), "payload_sha256_idiom"

    def _c3():
        rep = run_report([])
        return (
            rep["state"] == "MEASURED"
            and rep["results"] == []
            and rep["stats"] == {"receipts": 0, "verified": 0}
        ), "empty_run_measured_zero"

    def _c4():
        ops = [
            ["upsert_entity", {"kind": "k", "id": "a", "attrs": {}}],
            ["upsert_entity", {"kind": "k", "id": "b", "attrs": {}}],
        ]
        rep = run_report(ops)
        rids = [r["rid"] for r in rep["results"]]
        return rids == [1, 2] and rep["stats"]["receipts"] == 2, "rid_sequence_contiguous"

    def _c5():
        import shutil

        tmp = tempfile.mkdtemp(prefix="szl-dc-c5-")
        try:
            spec = {"clean_run": True, "refused_run": False, "empty_run": False, "mismatch_run": False, "multi_run": False}
            records, _ = build_synth_rundir(tmp, spec)
            chain = build_chain(records, spec)
            verdict = verify_receipts(chain)
            ok_before = verdict["decision"] == "VERIFIED"
            chain["records"][0]["recorded_report"]["stats"]["receipts"] = 99  # in-process tamper probe, disclosed
            verdict2 = verify_receipts(chain)
            return ok_before and verdict2["decision"] == "REJECTED", "tampered_chain_fails_closed"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _c6():
        ops = [["upsert_entity", {"kind": "k", "id": "i", "attrs": {"a": 1}}], ["snapshot_json", {}]]
        rep = run_report(ops)
        flat = canonical(rep).decode("utf-8")
        exported = all(field not in flat for field in _VOLATILE_FIELDS)
        snap_keys = set(rep["results"][1]) == {"schema", "entities", "snapshot_sha256"}
        return exported and snap_keys, "projection_omits_wall_clock"

    def _c7():
        refused = []
        for bad in (
            [["gelu", {}]],
            [["upsert_entity", "attrs-not-a-dict"]],
            [["upsert_entity", {"id": "x", "attrs": {}}]],
            [["verify_snapshot", {"tamper": "none"}]],
            [["verify_snapshot", {"tamper": "bogus"}]],
            [["receipt_stats", {"extra": 1}]],
        ):
            try:
                run_report(bad)
            except ChainError:
                refused.append(len(refused))
        return len(refused) == 6, "spec_guards_fail_closed"

    def _c8():
        ops = [["upsert_entity", {"kind": "k", "id": "i", "attrs": {"v": 1}}]]
        one = run_report(ops)
        two = run_report(ops)
        independent = canonical(one) == canonical(two)
        second = run_report([["receipt_stats", {}]])
        empty = second["stats"] == {"receipts": 0, "verified": 0}
        return independent and empty, "private_runs_independent"

    def _c9():
        import datacore as _dc

        doc = _dc.__doc__ or ""
        return "fail closed" in doc and "readback" in doc, "doctrine_header_honesty"

    def _c10():
        surface = ("upsert_entity", "verify_entity", "snapshot_json", "verify_snapshot", "receipt_stats")
        complete = all(callable(getattr(DataCore, name, None)) for name in surface)
        report = run_report(_demo_ops())
        verified_verdicts = [r for r in report["results"] if isinstance(r, dict) and r.get("verified") is True]
        mismatch = [r for r in report["results"] if isinstance(r, dict) and r.get("reason") == "MISSING"]
        return (
            complete
            and report["state"] == "MEASURED"
            and len(verified_verdicts) >= 1
            and len(mismatch) == 1
            and re.fullmatch(r"[0-9a-f]{64}", report["results"][0]["payload_sha256"]) is not None
        ), "kernel_surface_complete"

    measure("c1_run_determinism", _c1)
    measure("c2_payload_sha256_idiom", _c2)
    measure("c3_empty_run_measured_zero", _c3)
    measure("c4_rid_sequence_contiguous", _c4)
    measure("c5_tampered_chain_fails_closed", _c5)
    measure("c6_projection_omits_wall_clock", _c6)
    measure("c7_spec_guards_fail_closed", _c7)
    measure("c8_private_runs_independent", _c8)
    measure("c9_doctrine_header_honesty", _c9)
    measure("c10_kernel_surface_complete", _c10)

    return {
        "probes": probes,
        "n_total": len(probes),
        "n_ok": sum(1 for p in probes if p["ok"]),
        "all_ok": all(p["ok"] for p in probes),
    }


def probe_machine():
    """Machine facts, number-or-UNAVAILABLE. Reported, never gating."""
    cpu = os.cpu_count()
    if isinstance(cpu, int) and cpu > 0:
        cpu_report = cpu
    else:
        cpu_report = "UNAVAILABLE"
    ram_report = "UNAVAILABLE"  # no stdlib RAM probe; honest unavailable
    return {"cpu": cpu_report, "ram": ram_report}
