# AI assistance and training data

OpsForge uses a deterministic stack analyzer and file generator with optional
model assistance. AI suggestions are advisory and can fall back to
rule-based analysis or the starter template. Upload/import never trains a
model, starts customer CI or runs source code. The collector and fine-tuning
pipeline are independent of the application.

## Inference settings

The default is `AI_ENABLED=false`, `AI_PROVIDER=rule_based`. To use the existing
OpenRouter integration, configure `AI_ENABLED=true`, `AI_PROVIDER=openrouter`,
`OPENROUTER_API_KEY` and a reviewed `OPENROUTER_MODEL`; fallback options are
defined in [configuration](../backend/app/core/config.py). Model availability
and provider costs are external; do not assume a “free” model is always available.
Inspect AI diagnostics/model status in the application.

For a locally hosted OpenAI-compatible chat-completions server with a trained
adapter loaded, use:

```dotenv
AI_ENABLED=true
AI_PROVIDER=self_hosted
AI_MODEL_BASE_URL=http://127.0.0.1:8081/v1
AI_MODEL_NAME=opsforge-sft
AI_REQUEST_TIMEOUT_SECONDS=120
```

Set `AI_MODEL_NAME` to an actual served model ID, and `AI_MODEL_API_KEY` only
when the inference service requires it. For a container backend, use a private,
reachable address rather than assuming its own localhost is the model host.
Writing files, reading an imported repository and analyzing a cluster each have
`AI_GENERATION_BUDGET_SECONDS` (default 40) for all their questions to the model
together. After that, templates and rules answer. A long per-request timeout does
not extend this budget. File generation also uses `AI_GENERATION_CONCURRENCY`
(default 4). OpsMind has a limit of its own.

With an external provider, the project description, details of imported repositories,
and the events, logs and deployment YAML of failing pods leave the server. The settings
page tells users so. Known forms of passwords and keys are removed first, with the same
rules as in OpsMind. Do not send secrets, raw credentials or private repository content
to an unapproved external provider. Sanitization is not a substitute for review.

## SFT task contracts

The authoritative prompt and normalization logic is
[`backend/app/services/ai_service.py`](../backend/app/services/ai_service.py).
Train on the actual application input shape and strict JSON output, not on
unpaired YAML or arbitrary raw GitHub repositories.

| Task | Runtime input | Required output |
| --- | --- | --- |
| Generated file improvement | `task`, `constraints`, `project`, `analysis`, `file` (file_name, file_path, file_type, starter content), `required_json_shape` | One object `{"content":"one complete file"}` |
| Refine project profile | `task`, `constraints`, `static_analysis`, `fallback_profile`, shape | Profile shown below |
| Short Kubernetes incident fix | Sanitized pod/namespace/status/phase/ready/restarts/events + rule analysis and constraints | `likely_cause`, `suggested_fix`, `recommended_command`, `severity`, `confidence` |
| Detailed Kubernetes incident fix | Sanitized evidence and rule-based analysis + constraints | `likely_cause`, `suggested_fix`, `recommended_command`, `patch_preview`, `evidence_used`, `risk_level`, `safe_to_execute`, `confidence` |

All outputs are JSON objects without Markdown fences. Severity for short fixes
is `Low|Medium|High|Critical`; confidence and risk level use
`low|medium|high`. Unknown commands or facts should remain empty, not guessed.
For detailed fixes prefer inspection commands; when a patch is unclear or risky,
`patch_preview=""` and `safe_to_execute=false`. Never fabricate credentials,
events or deployment outcomes.

Project profile shape (example with unknown numeric ports represented as 0;
do not infer a real port without evidence):

```json
{
  "project_type": "unknown",
  "confidence": "low",
  "frontend": {
    "enabled": false, "framework": "", "root": "", "package_manager": "",
    "install_command": "", "build_command": "", "start_command": "",
    "output_dir": "", "port": 0
  },
  "backend": {
    "enabled": false, "framework": "", "root": "", "package_manager": "",
    "install_command": "", "start_command": "", "health_path": "", "port": 0
  },
  "databases": [], "cache": [], "environment_variables": [], "notes": []
}
```

The generator's prompts preserve file identity, project roots, package manager,
declared scripts/ports and safe defaults. Dockerfile refinement keeps the
template install command/port and uses declared scripts; Compose refinement
preserves actual settings; Kubernetes normalization checks identities and
namespace safety; guide text must preserve declared dependencies.
Read the file-specific validators in `ai_service.py` before producing training
pairs. Syntax/security screens do not prove runtime correctness.

## Independent EC2 collection

The collector is an operator-managed Linux process outside this application
repository. Its code was prepared in the separate dataset workspace. It uses
public source archives pinned to Git commits, license evidence, secret screening,
size bounds, deduplication against existing provenance/hash seeds, compressed
batches and a persistent checkpoint. It does not execute collected repository
builds or scripts.

The current collection design is a bounded seven-day run, fourteen non-overlapping
12-hour release windows, followed by a cumulative deduplicated seven-day release.
Within each patch, the uploaded batch files and assembled release are separate
storage views of the same data, not additional unique examples. Collection
targets are forecasts; measured manifests establish the actual counts.

On the collector EC2 host:

- Program directory: `/opt/opsforge-collector/`;
  `collector.py` and `release_runner.py`.
- State/checkpoint/queued uploads and protected rclone config:
  `/var/lib/opsforge-collector/`. Never print the config or refresh token.
- Service: `opsforge-dataset-7day.service`. It schedules collection and verified
  releases, not model training or deployment of OpsForge.
- Destination: authorized Google Drive folder `OpsForge-EC2-collector`;
  `collections/<run-id>/patch-01/batches/`, then
  `patch-01/release/` through `patch-14/release/`, and
  `full-7-day/`. The full dataset reuses the same patch records.

Files in each completed release:

| File | Meaning |
| --- | --- |
| `artifacts.jsonl.gz` | Pinned source artifact, normalized identity/content hash, repository/commit/path/license notices and evidence. |
| `sft-candidates.jsonl.gz` | Candidate chat-format source-evidence single-file generation pairs, linked to artifact hashes. Not the exact application file-improvement task automatically. |
| `manifest.json` | Counts, hashes, task/type coverage, quality classification and collection window. |

The runner verifies source/assistant-content hashes and JSON structure,
deduplicates, uploads via rclone, verifies uploaded batch files before
deleting local copies, and aggregates patch manifests. Upload failure retains
local pending data; remote authorization may expire if the OAuth client is
still in testing. Reauthorize securely if needed; do not replace the Google
Drive path or combine unrelated accounts. OAuth scope is the restricted
`drive.file`, with access to collector-created files. Prior datasets remain separate.
Keep enough disk and Drive storage; collection is bounded independently of EC2
instance lifecycle. No automatic instance termination is implied.

Use a manifest or a one-off service check rather than continuous monitoring:

```bash
systemctl status opsforge-dataset-7day.service --no-pager
journalctl -u opsforge-dataset-7day.service -n 30 --no-pager
df -h /var/lib/opsforge-collector
```

Check the intended collector host via authorized SSM or operator access;
never run this against staging or production.

## Prepare the training set

The target under evaluation is **Qwen2.5-Coder-1.5B-Instruct with LoRA**.
This is a model-training plan, not an assertion that an adapter is trained or
running. Use the first completed patch to prepare a small initial experiment; use
later patches to broaden coverage, and do not train on both individual patches
and the overlapping full dataset.

1. Verify archive SHA-256 values against each release manifest. Preserve license
   notices, commits and source evidence. Exclude prohibited, unknown-license,
   secret-bearing and unrelated records. Deduplicate by content/lineage and
   maintain repository-disjoint train/validation/test splits; never include
   held-out entries from the existing dataset in new training.
2. Validate file syntax/schema and safe defaults (Dockerfile/Compose, actionlint,
   Kubernetes schema/API checks, Helm render with actual chart context, Terraform
   validation without live credentials). Test representative workflows in an
   isolated sandbox without exposing infrastructure or running unknown source
   on the collector. Static screens alone are not deployment validation.
3. Transform the source-evidence candidates into reviewed, app-shaped pairs for
   **one** file improvement (starter + corrected reference), not merely
   generating historical code from a filename. Include Docker, Compose, CI,
   Kubernetes, Helm, Argo CD, Terraform and docs. Some artifact types may remain
   retrieval/reference material only.
4. Build separate project-profile and short/detailed Kubernetes incident sets
   from verified/sanitized evidence and explicitly labeled deterministic
   fixtures. Do not manufacture observations, repeat superficial variants
   to inflate counts, or treat source artifact pairs as incident diagnoses.
5. Validate JSON shapes, evidence agreement, safety, commands, schema/logs,
   and total token length against model/training configuration. Hold out a
   stable evaluation set spanning React/Vite, FastAPI, Node/Express, Java/Maven,
   incomplete repositories and representative failure modes.
6. Train a baseline LoRA adapter; compare with deterministic rules/templates on
   held-out exact application prompts: JSON parse/schema validity, reference
   agreement, safe remediation, syntax/build checks and fallback rate. Measure
   performance before choosing adapter or enabling self-hosted inference.

Collection counts are **candidates**, not supervised gold data. No model should
be promoted on artifact count or archive size alone.
