# Phase 3A: OpsMind knowledge preparation

This additive offline tool prepares a reviewed DevOps knowledge base. The
existing AI generation, project-analysis and diagnosis APIs are unchanged.
It neither trains a model nor enables runtime retrieval. Do not commit corpus
exports, approval manifests or index files to Git.

## Data flow

1. Import the finalized audited release or canonical knowledge JSONL.
2. Validate provenance, pinned revision, file and license-notice hashes,
   supported license, static checks and sensitive-content screening. Exclude
   held-out lineages and identical held-out content, conflicting IDs and
   duplicate document content. All accepted rows are **review candidates**.
3. An authorized human reviews exact fingerprints, documentation provenance,
   license notices, technical validity and shared-use rights.
4. Build a versioned SQLite FTS5 index from only explicitly approved candidates.
5. Evaluate retrieval against independent queries. Later Phase 3B will wire
   the read-only index to OpsMind; Phase 3C will prepare and evaluate distinct
   chatbot SFT data.

## Using the finalized release

From `backend/`, point to an existing local, audited release directory:

```bash
python -m app.services.chatbot.knowledge.release_import \
  --release-dir "$RELEASE" \
  --output "$DATA/configuration.review.jsonl" \
  --report "$DATA/configuration.report.json"
```

The importer joins `artifact-corpus-train.jsonl`, `provenance.jsonl` and
`license-notices.jsonl` by exact IDs, validates file paths/hashes and source
repository/revision against provenance, checks notice hashes and matching
repository/revision, and includes all validation/test provenance in the
leakage guard. Only static configuration examples enter candidate output.
The source remains unchanged. Unknown raw EC2/Drive collector formats and
incident evidence need separate normalization and independent review; do not
assume collector flags are permissions or runtime verification.

Canonical `KnowledgeDocument` records or older audited JSONL/GZIP shards
with pinned revision, verified archive/notice, syntax and credential-screen
fields are supported by the separate preparation command:

```bash
python -m app.services.chatbot.knowledge.pipeline prepare \
  --input ../docs/chatbot-knowledge/bootstrap.jsonl \
  --output "$DATA/runbooks.review.jsonl" \
  --report "$DATA/runbooks.report.json"
```

The five authored bootstrap runbooks are **unapproved drafts**, not proof
of real incidents. Each source must have a stable document ID, title, domain,
kind, split, source URI, pinned revision, SPDX license, lineage, validation
state, content and SHA-256. Verified fixes additionally require a validation
reference; a candidate label is not independent attestation. JSONL input is
bounded (250,000 rows, 512 KB per row, 60,000 characters per document, 100,000
documents per publication). Coordinate lineage, content, and near-duplicate
review globally across shards and held-out cases.

## Explicit review and immutable publication

Review each normalized fingerprint and match it to the original source,
license notice and applicable rights. This is an example approval **shape**,
not a usable review:

```json
{"fingerprint":"<exact 64-character candidate fingerprint>","reviewed_by":"<authorized reviewer>","reviewed_at":"<ISO timestamp with timezone>","license_spdx":"<reviewed SPDX identifier>","license_notice":"<complete applicable notice and attribution>","rights_basis":"permissive_license","visibility":"shared_approved","approved_for_retrieval":true,"approved_for_training":false}
```

For operator-owned internal documentation use `LicenseRef-Operator-Owned`,
`operator_owned`, a `repo://opsforge/docs/` source, and actual ownership review.
Public reachability is not licensing permission. Do not index private
customer data in a shared corpus. Approvals are privileged, not signed; keep
them and the index under operator control, outside application write access.

After reviewing candidates, save the approved manifest separately:

```bash
python -m app.services.chatbot.knowledge.pipeline build \
  --candidates "$DATA/configuration.review.jsonl" \
  --approvals "$DATA/knowledge.approvals.jsonl" \
  --index "$DATA/knowledge-v001.sqlite" \
  --report "$DATA/build.report.json"

python -m app.services.chatbot.knowledge.pipeline evaluate \
  --index "$DATA/knowledge-v001.sqlite" \
  --queries "$DATA/retrieval-eval.jsonl" \
  --report "$DATA/retrieval-eval.report.json"
```

Evaluation rows have a `query` and `expected_document_ids` list. Metrics
include hit rate, document recall, reciprocal rank and mean query latency;
these assess retrieval, not model correctness. Pass each independent
chatbot evaluation case manifest using repeated `--heldout-cases` at
preparation and build time. Preserve the finalized release split boundaries
when publishing; the release importer already excludes related holdouts
from its candidate output. Only approved candidates with valid fingerprints
enter the index. The builder refuses to publish an empty index or overwrite
one by default, and checks SQLite/FTS integrity before publication.
Lexical retrieval uses bounded chunks and BM25; no embedding service is
required. Mount the index read-only for the future runtime integration.

## Verification boundaries

No collected file is executed; no network calls or application database
writes are made. Secret screening and exact lineage/content filters are
defense-in-depth, not an exhaustive privacy or semantic-deduplication
guarantee. Static checked configurations are not independently verified
deployment repairs. The offline tooling is locally tested with synthetic
fixtures. Actual dataset import counts measure review candidates, not
approved documents, trained weights or deployment readiness.

## Phase 3B — runtime retrieval configuration

After operator review and local evaluation, configure an approved index
through the independently disabled flags:

```dotenv
CHATBOT_ENABLED=true
CHATBOT_KNOWLEDGE_ENABLED=true
CHATBOT_KNOWLEDGE_INDEX_PATH=/path/to/read-only/knowledge-v001.sqlite
CHATBOT_KNOWLEDGE_TOP_K=3
```

Provide the chatbot model endpoint separately. The configured path is
operator-only and is never exposed to clients. Only the redacted user
question is used for local retrieval; private project files, history and
telemetry are not indexed or sent to a retrieval service. Bounded excerpts
enter the model context as untrusted reference material, not evidence of
a live project. Conversation evidence contains only provenance, validation
state, content hashes and index version; raw retrieved excerpts are not
persisted in the evidence. Answers may include excerpts under existing
privacy and retention controls. The UI distinguishes retrieved and cited
references, verified live context and stored records. Unavailable or empty
retrieval is shown explicitly and no operational action is executed.
