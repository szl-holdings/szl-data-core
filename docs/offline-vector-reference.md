# Offline exact vector reference

Research only. No persistent vector database, permissions check, provider connection, model inference, or runtime integration. The source core and receipt store remain unchanged. Caller-declared labels and hashes are not independently verified. Do not give this function private or live records; use only fictional fixtures.

This reference uses exact normalized cosine similarity, explicit scope (tenant, vertical, purpose, source revision, embedding revision), declared record admission, and expiry. Similarity scores are not proof. The output includes a deterministic hash for the output projection, not a signature or attestation. It is not a full commitment to every input. Diagnostic refusal counts are only for the offline fixture, not a live API or tenant-visible telemetry.

Run `python -B -m unittest discover -s tests -p test_vector_reference.py` and repeat with `python -B -O`.

Public research anchors: [pgvector](https://github.com/pgvector/pgvector), [MongoDB exact/approximate vector queries](https://www.mongodb.com/docs/vector-search/query/aggregation-stages/vector-search-stage/), [Qdrant hybrid retrieval](https://qdrant.tech/documentation/search/hybrid-queries/), [Weaviate hybrid search](https://weaviate.io/hybrid-search). Future work is an independently qualified retrieval projection, measured exact vs approximate recall, latency, storage, update and deletion, explicit source receipt binding, and independently reviewed authority plus rollback. No live database migration or third-party provisioning is implied.
