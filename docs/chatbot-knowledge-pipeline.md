# Phase 3A: OpsMind knowledge preparation

This additive offline tool prepares a reviewed DevOps knowledge base. The
existing AI generation, project-analysis and diagnosis APIs are unchanged.
It neither trains a model nor grants approval by itself. Runtime retrieval is
opt-in using the approved index described below. Do not commit corpus
exports, approval manifests or index files to Git.

## The guides of OpsForge

`docs/chatbot-knowledge/` holds short guides about common problems and about using
OpsForge. OpsMind may use a guide only after a person has read it and said yes. From
`backend/`, on your own computer:

```bash
mkdir -p ~/opsmind-knowledge && chmod 700 ~/opsmind-knowledge
export OPSMIND_KNOWLEDGE_OUTPUT_ROOT=~/opsmind-knowledge
python -m app.services.chatbot.knowledge.guides --reviewer "<your name>"
```

It shows one guide after the other and asks about each. The answers are kept in that
folder, so the next time it only asks about guides that are new or were changed. At the
end it writes `knowledge.sqlite` from the approved guides.

To use it in the cluster, create a ConfigMap from that file, mount it read-only into the
backend, and set `CHATBOT_KNOWLEDGE_ENABLED=true` and `CHATBOT_KNOWLEDGE_PATH` to the
mounted file. Keep the approvals and the index out of Git.

### Answers without the model

Some messages do not need the model, so they are answered at once:

- **Small talk**, such as "hello", "thanks" or "what can you do", gets a fixed reply from
  `backend/app/services/chatbot/small_talk.py`. The replies to a greeting, "how are you"
  and "thanks" take turns.
- **Common questions**, such as "my pod keeps restarting", get their approved guide as it
  is. `backend/app/services/chatbot/common_questions.py` lists the questions of each
  guide. Asked again, OpsMind asks for the error or the log, and after that the model
  answers.

Misspelled words and short forms, such as "restaring" and "how r u", are understood too.
Both only apply when the whole message is clear. Everything else goes to the model, and so
does every message that comes with a file. A guide is also not shown when the conversation
is about a file or looks at records such as logs. To add a question, add it to the list of
its guide. The guide itself stays unchanged, so it does not need a new review.

The rest of this page is about other sources, such as an audited collection of
configuration files.

## Data flow

1. Import the finalized audited release or canonical knowledge JSONL.
2. Validate provenance, pinned revision, file and license-notice hashes,
   supported license, static checks and sensitive-content screening. Exclude
   held-out lineages and identical held-out content, conflicting IDs and
   duplicate document content. All accepted rows are **review candidates**.
3. An authorized human reviews exact fingerprints, documentation provenance,
   license notices, technical validity and shared-use rights.
4. Build a versioned SQLite FTS5 index from only explicitly approved candidates.
5. Evaluate retrieval against independent queries. Phase 3B can use the
   read-only index at runtime; Phase 3C prepares and evaluates distinct chatbot
   SFT data.

## Using the finalized release

Before running the offline commands, create a dedicated absolute output
directory owned by the operator and not group/world writable. Configure it
explicitly. The commands use fixed output filenames inside this directory;
CLI arguments select inputs only, never write destinations. Symlink outputs
are rejected. Use a dedicated directory for each knowledge release or version
(e.g. a local `knowledge-v001` directory) to retain immutable prior releases. For example:

```bash
# Set DATA to a dedicated absolute local directory.
mkdir -p "$DATA"
chmod 700 "$DATA"
export OPSMIND_KNOWLEDGE_OUTPUT_ROOT="$DATA"
```

From `backend/`, point to an existing local, audited release directory:

```bash
python -m app.services.chatbot.knowledge.release_import \
  --release-dir "$RELEASE"
# Outputs: configuration.review.jsonl, configuration.report.json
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
  --input "$DATA/documents.jsonl"
# Outputs: knowledge.review.jsonl, prepare.report.json
```

Prepared documents are **unapproved drafts**, not proof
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
  --approvals "$DATA/knowledge.approvals.jsonl"
# Outputs: knowledge.sqlite, build.report.json

python -m app.services.chatbot.knowledge.pipeline evaluate \
  --index "$DATA/knowledge.sqlite" \
  --queries "$DATA/retrieval-eval.jsonl"
# Output: retrieval-eval.report.json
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

## Optional runtime retrieval

After independent review and retrieval evaluation, mount the immutable index
read-only into the backend and configure `CHATBOT_KNOWLEDGE_ENABLED=true` and
`CHATBOT_KNOWLEDGE_PATH` to its mounted path. With no model, OpsMind returns
only scoped evidence summaries and reference citations, not model-generated
repairs. Missing or invalid indexes are reported without exposing file paths.
