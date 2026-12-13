# szl-data-core

Sovereign estate data layer for the SZL Holdings / a11oy governed-AI estate.
Pure-stdlib Python on SQLite (WAL): no third-party services, no external dependencies.

Owner directive 2026-11-22: build our own data core to replace the Snowflake
dependency (solo build, green light).

## Scope and data boundary

Clinical and patient-data scope is UNKNOWN. The excerpt does not state that the repository is non-clinical or not for clinical use, and it does not state a no PHI, no patient data, or synthetic-only policy. It specifies pure-stdlib Python on SQLite (WAL), with no third-party services or external dependencies.

## Doctrine
- GitHub is the source of truth; Hugging Face mirrors.
- Every stored row is receipt-verified: readback-or-it-didn't-happen.
- MEASURED != PASS; fail closed.
- No secrets in code; no third-party runtime.

## What it provides
- DataCore(path): sqlite WAL-backed store with entities + receipts tables.
- upsert_entity(kind, id, attrs) -> receipt with payload_sha256
- verify_entity(kind, id) -> readback verification (fail-closed)
- snapshot_json() -> canonical export with snapshot_sha256
- verify_snapshot(snap) -> tamper detection (SNAPSHOT_SHA_MISMATCH / ENTITY_MISMATCH)
- receipt_stats() -> receipts/verified counts

## Self-test receipt
Executed on device betterwithage, 2026-11-22T23:40Z:
PASS T1 upsert+verify / PASS T2 fail-closed missing / PASS T3 idempotent update /
PASS T4 snapshot verified / PASS T5 tamper detected / PASS T6 receipts counted /
SELFTEST_DONE fails=0

Run it: python -u -B selftest.py

## What this is NOT

- It does not use third-party services or external dependencies; it uses pure-stdlib Python on SQLite (WAL).
- It does not treat Hugging Face as the source of truth; GitHub is the source of truth and Hugging Face mirrors.
- It does not treat MEASURED as PASS; verification fails closed.
- It does not store rows without receipt verification and readback.
- It does not permit secrets in code or a third-party runtime.

## License
Apache-2.0 (see LICENSE).
