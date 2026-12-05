# SPDX-License-Identifier: Apache-2.0
# © 2026 SZL Holdings · Stephen P. Lutar · ORCID 0009-0001-0110-4173
"""Portability chain tests for szl-data-core (FA4/TK lane).

Runs under pytest (python -m pytest -q tests) AND standalone with zero
dependencies (python -B tests/test_portability.py), matching this repo's
pure-stdlib CI doctrine: no third-party service, no test-framework
install. Both modes execute the identical assertions.
"""

import contextlib
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from portability import (  # noqa: E402
    CHAIN_KIND,
    GENESIS,
    LAMBDA_STATUS,
    PRODUCTION_ADMISSION,
    RUN_SCHEMA,
    SYNTH_SPEC_FLAGS,
    UNSIGNED_HONEST,
    ChainError,
    build_chain,
    build_synth_rundir,
    canonical,
    make_record,
    normalize_relpath,
    probe_engines,
    probe_machine,
    record_id,
    replay_record,
    run_report,
    strict_load,
    synth_fixture_set,
    verify_receipts,
)


class _Caught:
    """Holder for the exception caught by _raises (pytest.raises analog)."""

    def __init__(self):
        self.exc = None

    def __str__(self):
        return str(self.exc)


@contextlib.contextmanager
def _raises(exc_type):
    """Standalone-compatible raises helper (pytest.raises equivalent).

    Usage: `with _raises(ChainError) as caught: ...` then assert on
    `str(caught)` AFTER the with-block (the exception is captured on exit).
    """
    caught = _Caught()
    try:
        yield caught
    except exc_type as exc:
        caught.exc = exc
        return
    except Exception as exc:  # noqa: BLE001
        raise AssertionError("wrong exception: " + type(exc).__name__ + ": " + str(exc))
    raise AssertionError("expected " + exc_type.__name__ + " not raised")


ALL_FLAGS = {name: False for name in SYNTH_SPEC_FLAGS}


def _spec(**on):
    spec = dict(ALL_FLAGS)
    for key in on:
        spec[key] = True
    return spec


def _clean_record():
    ops = [
        ["upsert_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/szl-kernels", "attrs": {"license": "apache-2.0"}}],
        ["verify_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/szl-kernels"}],
    ]
    return make_record("runs/clean/receipt.json", ops)


# --- surface and constants -------------------------------------------------


def test_chain_kind():
    assert CHAIN_KIND == "szl-data-core/portability-chain/v1"


def test_run_schema():
    assert RUN_SCHEMA == "szl.datacore.receipt-run/v1"


def test_genesis_is_zero64():
    assert GENESIS == "0" * 64 and len(GENESIS) == 64


def test_unsigned_honest_line():
    assert "never signs" in UNSIGNED_HONEST


def test_production_admission_not_evaluated():
    assert PRODUCTION_ADMISSION == "NOT_EVALUATED"


def test_lambda_conjecture_untouched():
    assert "Conjecture 1" in LAMBDA_STATUS and "open" in LAMBDA_STATUS


# --- strict_load -------------------------------------------------------------


def test_strict_load_valid():
    assert strict_load('{"a": 1, "b": [true, null]}') == {"a": 1, "b": [True, None]}


def test_strict_load_duplicate_key():
    with _raises(ChainError) as caught:
        strict_load('{"a": 1, "a": 2}')
    assert "STRICT_LOAD_DUPLICATE_KEY" in str(caught)


def test_strict_load_nan_refused():
    with _raises(ChainError) as caught:
        strict_load('{"a": NaN}')
    assert "STRICT_LOAD_NONFINITE" in str(caught)


def test_strict_load_infinity_refused():
    with _raises(ChainError) as caught:
        strict_load('{"a": Infinity}')
    assert "STRICT_LOAD_NONFINITE" in str(caught)


def test_strict_load_non_string():
    with _raises(ChainError) as caught:
        strict_load({"a": 1})
    assert "STRICT_LOAD_MALFORMED" in str(caught)


def test_strict_load_garbage():
    with _raises(ChainError) as caught:
        strict_load("{not json")
    assert "STRICT_LOAD_MALFORMED" in str(caught)


def test_canonical_sorts_and_tightens():
    assert canonical({"b": 1, "a": 2}) == b'{"a":2,"b":1}'


def test_canonical_refuses_nan():
    with _raises(ValueError):
        canonical({"a": float("nan")})


# --- normalize_relpath -------------------------------------------------------


def test_relpath_backslash_normalized():
    assert normalize_relpath("runs\\clean\\receipt.json") == "runs/clean/receipt.json"


def test_relpath_drive_refused():
    with _raises(ChainError) as caught:
        normalize_relpath("C:/runs/receipt.json")
    assert "RELPATH_DRIVE_PREFIX_REFUSED" in str(caught)


def test_relpath_absolute_refused():
    with _raises(ChainError) as caught:
        normalize_relpath("/runs/receipt.json")
    assert "RELPATH_ABSOLUTE_REFUSED" in str(caught)


def test_relpath_traversal_refused():
    with _raises(ChainError) as caught:
        normalize_relpath("runs/../receipt.json")
    assert "RELPATH_TRAVERSAL_REFUSED" in str(caught)


def test_relpath_empty_refused():
    with _raises(ChainError) as caught:
        normalize_relpath("")
    assert "RELPATH_MALFORMED" in str(caught)


def test_relpath_double_slash_refused():
    with _raises(ChainError) as caught:
        normalize_relpath("runs//receipt.json")
    assert "RELPATH_MALFORMED" in str(caught)


# --- fail-closed op spec ------------------------------------------------------


def test_unknown_op_fails_closed():
    with _raises(ChainError) as caught:
        run_report([["gelu", {}]])
    assert "OPS_ENTRY_MALFORMED" in str(caught)


def test_attrs_not_dict_fails_closed():
    with _raises(ChainError) as caught:
        run_report([["upsert_entity", "attrs-not-a-dict"]])
    assert "OPS_ATTRS_MALFORMED" in str(caught)


def test_missing_required_attr_fails_closed():
    with _raises(ChainError) as caught:
        run_report([["upsert_entity", {"id": "x", "attrs": {}}]])
    assert "OP_ATTRS_MISSING:kind" in str(caught)


def test_empty_kind_fails_closed():
    with _raises(ChainError) as caught:
        run_report([["upsert_entity", {"kind": "", "id": "x", "attrs": {}}]])
    assert "OP_ATTRS_MALFORMED:kind" in str(caught)


def test_unknown_attr_key_fails_closed():
    with _raises(ChainError) as caught:
        run_report([["verify_entity", {"kind": "k", "id": "i", "extra": 1}]])
    assert "OP_ATTRS_UNKNOWN:extra" in str(caught)


def test_bad_tamper_label_fails_closed():
    with _raises(ChainError) as caught:
        run_report([["verify_snapshot", {"tamper": "bogus"}]])
    assert "OP_TAMPER_MALFORMED" in str(caught)


def test_receipt_stats_takes_no_attrs():
    with _raises(ChainError) as caught:
        run_report([["receipt_stats", {"extra": 1}]])
    assert "OP_ATTRS_UNKNOWN:extra" in str(caught)


def test_verify_snapshot_without_prior_snapshot_fails_closed():
    with _raises(ChainError) as caught:
        run_report([["verify_snapshot", {"tamper": "none"}]])
    assert "OPS_SEQUENCE_MALFORMED" in str(caught)


def test_upsert_attrs_must_be_json_scalar():
    with _raises(ChainError) as caught:
        run_report([["upsert_entity", {"kind": "k", "id": "i", "attrs": object()}]])
    assert "OP_ATTRS_MALFORMED:attrs" in str(caught)


# --- run_report: measured, refused, honest verdicts ---------------------------


def _demo_report():
    return run_report(
        [
            ["upsert_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/szl-kernels", "attrs": {"license": "apache-2.0", "card": True}}],
            ["upsert_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/szl-papers", "attrs": {"license": "apache-2.0"}}],
            ["verify_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/szl-kernels"}],
            ["verify_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/does-not-exist"}],
            ["snapshot_json", {}],
            ["verify_snapshot", {"tamper": "none"}],
            ["receipt_stats", {}],
        ]
    )


def test_clean_run_measured():
    rep = _demo_report()
    assert rep["schema"] == RUN_SCHEMA
    assert rep["state"] == "MEASURED"
    assert len(rep["results"]) == 7
    assert rep["stats"] == {"receipts": 2, "verified": 1}


def test_missing_entity_honest_verdict():
    rep = _demo_report()
    assert rep["results"][3] == {"verified": False, "reason": "MISSING"}


def test_snapshot_projection_omits_exported_at():
    rep = _demo_report()
    snap = rep["results"][4]
    assert set(snap) == {"schema", "entities", "snapshot_sha256"}
    assert snap["schema"] == "szl.datacore.snapshot/v1"
    assert len(snap["entities"]) == 2


def test_report_carries_no_wall_clock():
    flat = json.dumps(_demo_report())
    assert "created_at" not in flat
    assert "exported_at" not in flat


def test_empty_run_measured_zero():
    rep = run_report([])
    assert rep["state"] == "MEASURED"
    assert rep["results"] == []
    assert rep["stats"] == {"receipts": 0, "verified": 0}


def test_run_determinism():
    assert canonical(_demo_report()) == canonical(_demo_report())


def test_private_runs_independent():
    ops = [["upsert_entity", {"kind": "k", "id": "i", "attrs": {"v": 1}}]]
    one = run_report(ops)
    two = run_report(ops)
    assert canonical(one) == canonical(two)
    fresh = run_report([["receipt_stats", {}]])
    assert fresh["stats"] == {"receipts": 0, "verified": 0}


def test_idempotent_update_changes_payload_sha():
    base = [["upsert_entity", {"kind": "k", "id": "i", "attrs": {"a": 1}}]]
    rep1 = run_report(base)
    rep2 = run_report([["upsert_entity", {"kind": "k", "id": "i", "attrs": {"a": 1, "b": 2}}]])
    assert rep1["results"][0]["payload_sha256"] != rep2["results"][0]["payload_sha256"]


def test_upsert_twice_two_receipt_rows():
    rep = run_report(
        [
            ["upsert_entity", {"kind": "k", "id": "i", "attrs": {"a": 1}}],
            ["upsert_entity", {"kind": "k", "id": "i", "attrs": {"a": 2}}],
        ]
    )
    assert [r["rid"] for r in rep["results"]] == [1, 2]
    assert rep["stats"]["receipts"] == 2


def test_kind_filtered_snapshot():
    rep = run_report(
        [
            ["upsert_entity", {"kind": "a", "id": "x1", "attrs": {}}],
            ["upsert_entity", {"kind": "b", "id": "x2", "attrs": {}}],
            ["snapshot_json", {"kind": "a"}],
        ]
    )
    snap = rep["results"][2]
    assert [e["id"] for e in snap["entities"]] == ["x1"]


def test_non_jsonable_attrs_is_honest_refusal():
    rep = run_report([["upsert_entity", {"kind": "k", "id": "i", "attrs": {"s": set()}}]])
    assert rep["state"] == "RUN_REFUSED"
    assert rep["error"] == "TypeError"
    assert rep["results"] == []


def test_tamper_sha_snapshot_mismatch():
    rep = run_report(
        [
            ["upsert_entity", {"kind": "k", "id": "i", "attrs": {"a": 1}}],
            ["snapshot_json", {}],
            ["verify_snapshot", {"tamper": "sha"}],
        ]
    )
    verdict = rep["results"][2]
    assert verdict["reason"] == "SNAPSHOT_SHA_MISMATCH"
    assert verdict["claimed"] == GENESIS
    assert verdict["actual"] == rep["results"][1]["snapshot_sha256"]


def test_tamper_attr_snapshot_mismatch():
    rep = run_report(
        [
            ["upsert_entity", {"kind": "k", "id": "i", "attrs": {"a": 1}}],
            ["snapshot_json", {}],
            ["verify_snapshot", {"tamper": "attr"}],
        ]
    )
    assert rep["results"][2]["reason"] == "SNAPSHOT_SHA_MISMATCH"
    assert rep["state"] == "MEASURED"


def test_tamper_attr_fixed_sha_entity_mismatch():
    rep = run_report(
        [
            ["upsert_entity", {"kind": "k", "id": "i", "attrs": {"a": 1}}],
            ["snapshot_json", {}],
            ["verify_snapshot", {"tamper": "attr_fixed_sha"}],
        ]
    )
    assert rep["results"][2] == {"verified": False, "reason": "ENTITY_MISMATCH", "entity": "i"}


def test_entities_missing_is_honest_keyerror_refusal():
    rep = run_report(
        [
            ["upsert_entity", {"kind": "k", "id": "i", "attrs": {"a": 1}}],
            ["snapshot_json", {}],
            ["verify_snapshot", {"tamper": "entities_missing"}],
        ]
    )
    assert rep["state"] == "RUN_REFUSED"
    assert rep["error"] == "KeyError"
    assert len(rep["results"]) == 2  # results before the refusal kept verbatim


def test_honest_verdicts_are_not_refusals():
    rep = run_report(
        [
            ["upsert_entity", {"kind": "k", "id": "i", "attrs": {"a": 1}}],
            ["snapshot_json", {}],
            ["verify_snapshot", {"tamper": "attr"}],
        ]
    )
    assert rep["state"] == "MEASURED"
    assert rep["results"][2]["verified"] is False


# --- records, replay, parity ---------------------------------------------------


def test_make_record_runs_kernel():
    rec = _clean_record()
    assert rec["recorded_report"]["state"] == "MEASURED"
    assert rec["recorded_report"]["stats"]["receipts"] == 1


def test_record_id_hex64_deterministic():
    rec = _clean_record()
    assert record_id(rec) == record_id(rec)
    assert len(record_id(rec)) == 64


def test_replay_parity_clean():
    outcome = replay_record(_clean_record())
    assert outcome["parity"] is True


def test_replay_parity_refusal():
    rec = make_record(
        "runs/refused/receipt.json",
        [["snapshot_json", {}], ["verify_snapshot", {"tamper": "entities_missing"}]],
    )
    assert rec["recorded_report"]["state"] == "RUN_REFUSED"
    assert replay_record(rec)["parity"] is True


def test_replay_parity_mismatch_verdicts():
    rec = make_record(
        "runs/mismatch/receipt.json",
        [
            ["upsert_entity", {"kind": "k", "id": "i", "attrs": {"a": 1}}],
            ["snapshot_json", {}],
            ["verify_snapshot", {"tamper": "attr_fixed_sha"}],
        ],
    )
    assert rec["recorded_report"]["results"][2]["reason"] == "ENTITY_MISMATCH"
    assert replay_record(rec)["parity"] is True


def test_replay_parity_fails_on_tampered_report():
    rec = _clean_record()
    rec["recorded_report"]["stats"]["receipts"] = 99
    assert replay_record(rec)["parity"] is False


def test_make_record_rejects_bad_relpath():
    with _raises(ChainError):
        make_record("/abs/receipt.json", [])


# --- build_chain -----------------------------------------------------------------


def test_build_chain_seals():
    chain = build_chain([_clean_record()], _spec(clean_run=True))
    assert chain["kind"] == CHAIN_KIND
    assert set(chain["inputs"]) == {"runs/clean/receipt.json"}
    assert len(chain["self_hash"]) == 64
    assert chain["signature"] == UNSIGNED_HONEST


def test_build_chain_no_records():
    with _raises(ChainError) as caught:
        build_chain([], _spec())
    assert "BUILD:NO_RECORDS" in str(caught)


def test_build_chain_duplicate_relpath():
    with _raises(ChainError) as caught:
        build_chain([_clean_record(), _clean_record()], _spec())
    assert "BUILD:DUPLICATE_RELPATH" in str(caught)


def test_build_chain_prev_malformed():
    with _raises(ChainError) as caught:
        build_chain([_clean_record()], _spec(), prev="short")
    assert "BUILD:PREV_MALFORMED" in str(caught)


def test_build_chain_spec_unknown_flag():
    with _raises(ChainError) as caught:
        build_chain([_clean_record()], dict(_spec(), bogus=True))
    assert "SPEC_UNKNOWN_FLAG" in str(caught)


def test_build_chain_spec_missing_flag():
    spec = _spec()
    del spec["empty_run"]
    with _raises(ChainError) as caught:
        build_chain([_clean_record()], spec)
    assert "SPEC_MISSING_FLAG:empty_run" in str(caught)


def test_build_chain_spec_flag_not_bool():
    with _raises(ChainError) as caught:
        build_chain([_clean_record()], dict(_spec(), clean_run=1))
    assert "SPEC_FLAG_NOT_BOOL" in str(caught)


# --- verify_receipts ----------------------------------------------------------------


def _chain_from_spec(spec, root):
    records, _ = build_synth_rundir(root, spec)
    return build_chain(records, spec)


def test_verify_clean_chain_verified():
    with tempfile.TemporaryDirectory() as tmp:
        chain = _chain_from_spec(_spec(clean_run=True, refused_run=True, empty_run=True, mismatch_run=True, multi_run=True), tmp)
        verdict = verify_receipts(chain)
        assert verdict["decision"] == "VERIFIED"
        assert verdict["parity_pass"] == 5
        assert verdict["n_audited"] == 5
        assert verdict["fail_reasons"] == []


def test_verify_signature_tamper_rejected():
    with tempfile.TemporaryDirectory() as tmp:
        chain = _chain_from_spec(_spec(clean_run=True), tmp)
        chain["signature"] = "SIGNED_BY_SOMEONE"
        verdict = verify_receipts(chain)
        assert verdict["decision"] == "REJECTED"
        assert "SIGNATURE_NOT_UNSIGNED_HONEST" in verdict["fail_reasons"]


def test_verify_self_hash_tamper_rejected():
    with tempfile.TemporaryDirectory() as tmp:
        chain = _chain_from_spec(_spec(clean_run=True), tmp)
        chain["self_hash"] = "0" * 64
        verdict = verify_receipts(chain)
        assert "SELF_HASH_MISMATCH" in verdict["fail_reasons"]


def test_verify_input_hash_tamper_rejected():
    with tempfile.TemporaryDirectory() as tmp:
        chain = _chain_from_spec(_spec(clean_run=True), tmp)
        rel = list(chain["inputs"])[0]
        chain["inputs"][rel] = "0" * 64
        verdict = verify_receipts(chain)
        assert any("INPUT_HASH_MISMATCH" in r for r in verdict["fail_reasons"])


def test_verify_input_orphan_rejected():
    with tempfile.TemporaryDirectory() as tmp:
        chain = _chain_from_spec(_spec(clean_run=True), tmp)
        chain["inputs"]["runs/ghost/receipt.json"] = "0" * 64
        verdict = verify_receipts(chain)
        assert any("INPUT_ORPHAN" in r for r in verdict["fail_reasons"])


def test_verify_duplicate_record_rejected():
    with tempfile.TemporaryDirectory() as tmp:
        chain = _chain_from_spec(_spec(clean_run=True), tmp)
        chain["records"].append(dict(chain["records"][0]))
        verdict = verify_receipts(chain)
        assert any("DUPLICATE_RELPATH" in r for r in verdict["fail_reasons"])


def test_verify_parity_fail_when_report_tampered_with_matching_hash():
    rec = _clean_record()
    rec["recorded_report"]["stats"]["receipts"] = 99
    chain = build_chain([rec], _spec(clean_run=True))
    # inputs map matches the tampered record bytes, so parity itself fails
    verdict = verify_receipts(chain)
    assert verdict["decision"] == "REJECTED"
    assert any("PARITY_FAIL" in r for r in verdict["fail_reasons"])


def test_verify_kind_mismatch_rejected():
    with _raises(ChainError) as caught:
        verify_receipts({"kind": "other/v1"})
    assert "VERIFY:KIND_MISMATCH" in str(caught)


def test_verdict_honesty_fields():
    with tempfile.TemporaryDirectory() as tmp:
        chain = _chain_from_spec(_spec(clean_run=True), tmp)
        verdict = verify_receipts(chain)
        assert verdict["production_admission"] == "NOT_EVALUATED"
        assert "Conjecture 1" in verdict["lambda_status"]
        assert isinstance(verdict["wall_ms"], (int, float))


def test_wall_ms_reported_never_gating():
    with tempfile.TemporaryDirectory() as tmp:
        chain = _chain_from_spec(_spec(clean_run=True), tmp)
        verdict = verify_receipts(chain)
        assert verdict["decision"] == "VERIFIED"
        assert verdict["wall_ms"] >= 0


# --- synth fixtures -----------------------------------------------------------------


def test_synth_fixture_set_all():
    fixtures = synth_fixture_set(_spec(clean_run=True, refused_run=True, empty_run=True, mismatch_run=True, multi_run=True))
    names = [name for name, _ in fixtures]
    assert names == ["clean", "refused", "empty", "mismatch", "clean-run2"]


def test_synth_nothing_selected():
    with _raises(ChainError) as caught:
        synth_fixture_set(_spec())
    assert "SYNTH:NO_FIXTURES_SELECTED" in str(caught)


def test_build_synth_rundir_writes_canonical_ops():
    with tempfile.TemporaryDirectory() as tmp:
        records, relpaths = build_synth_rundir(tmp, _spec(clean_run=True))
        assert relpaths == ["runs/clean/ops.json"]
        with open(os.path.join(tmp, "runs", "clean", "ops.json"), "rb") as handle:
            assert handle.read() == canonical(records[0]["ops"])


def test_build_synth_rundir_root_malformed():
    with _raises(ChainError) as caught:
        build_synth_rundir("", _spec(clean_run=True))
    assert "SYNTH:ROOT_MALFORMED" in str(caught)


def test_synth_records_verify():
    with tempfile.TemporaryDirectory() as tmp:
        spec = _spec(clean_run=True, refused_run=True, empty_run=True, mismatch_run=True, multi_run=True)
        chain = _chain_from_spec(spec, tmp)
        verdict = verify_receipts(chain)
        assert verdict["decision"] == "VERIFIED"
        assert verdict["parity_pass"] == 5


def test_synth_refused_fixture_is_honest_refusal():
    with tempfile.TemporaryDirectory() as tmp:
        records, _ = build_synth_rundir(tmp, _spec(refused_run=True))
        assert records[0]["recorded_report"]["state"] == "RUN_REFUSED"
        assert records[0]["recorded_report"]["error"] == "KeyError"


# --- probes -------------------------------------------------------------------------


def test_probe_engines_all_ok():
    result = probe_engines()
    assert result["n_total"] == 10
    assert result["all_ok"] is True
    assert [p["ok"] for p in result["probes"]] == [True] * 10


def test_probe_machine_honest_unavailable():
    machine = probe_machine()
    assert machine["cpu"] == "UNAVAILABLE" or (isinstance(machine["cpu"], int) and machine["cpu"] > 0)
    assert machine["ram"] == "UNAVAILABLE"


# --- kernel integration (selftest parity) ---------------------------------------------


def test_kernel_selftest_semantics_replay():
    rep = run_report(
        [
            ["upsert_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/szl-kernels", "attrs": {"license": "apache-2.0", "card": True}}],
            ["verify_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/szl-kernels"}],
            ["verify_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/does-not-exist"}],
            ["upsert_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/szl-kernels", "attrs": {"license": "apache-2.0", "card": True, "topics": 2}}],
            ["verify_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/szl-kernels"}],
            ["snapshot_json", {}],
            ["verify_snapshot", {"tamper": "none"}],
            ["receipt_stats", {}],
        ]
    )
    assert rep["state"] == "MEASURED"
    assert rep["results"][1]["verified"] is True          # T1
    assert rep["results"][2]["reason"] == "MISSING"       # T2
    assert rep["results"][3]["payload_sha256"] != rep["results"][0]["payload_sha256"]  # T3
    assert rep["results"][6]["verified"] is True and rep["results"][6]["entities"] == 1  # T4
    assert rep["stats"] == {"receipts": 2, "verified": 2}  # T6


def test_kernel_tamper_detection_through_port():
    rep = run_report(
        [
            ["upsert_entity", {"kind": "hf_repo", "id": "SZLHOLDINGS/szl-kernels", "attrs": {"license": "apache-2.0"}}],
            ["snapshot_json", {}],
            ["verify_snapshot", {"tamper": "attr"}],
        ]
    )
    assert rep["results"][2]["verified"] is False         # T5 parity


def test_module_surface_complete():
    import portability

    for name in (
        "CHAIN_KIND",
        "RUN_SCHEMA",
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
    ):
        assert hasattr(portability, name), name


# --- standalone runner (pure-stdlib CI mode) -------------------------------------------


def _standalone_main():
    tests = [
        (name, obj)
        for name, obj in sorted(globals().items())
        if name.startswith("test_") and callable(obj)
    ]
    passed = 0
    failed = 0
    for name, obj in tests:
        try:
            obj()
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print("FAIL " + name + ": " + type(exc).__name__ + ": " + str(exc))
        else:
            passed += 1
            print("PASS " + name)
    print("PORTABILITY_DONE passed=%d failed=%d total=%d" % (passed, failed, len(tests)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(_standalone_main())
