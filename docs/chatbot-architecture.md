# OpsMind — detailed DevOps intelligence architecture

**Status:** Target architecture; Phase 1 foundation and Phase 2 operational evidence included in the proposed patch
**Date:** 2026-12-24
**Repository:** `OpsForge`
**Repository baseline reviewed:** `0ce7a51` (branch `fix/login-footer-actions`)
**Intended location:** `docs/chatbot-architecture.md`

## 1. Purpose and scope

Add OpsMind, a project-aware DevOps intelligence assistant as a new feature inside OpsForge. OpsMind helps users understand, troubleshoot, and propose fixes for their projects across configuration authoring, CI/CD, deployment, GitOps, Kubernetes, monitoring, logs, incidents, security, and infrastructure.

This is an additive feature, not a replacement for the existing AI. The existing AI service, project analysis, file generation, incident diagnosis, incident reports, healing workflow, deployment pages, and monitoring pages remain available and retain their APIs and behavior. The chatbot has a separate route, conversation state, prompts, response contract, evaluation suite, and feature flag. It may reuse authorized data and provider infrastructure, but does not invoke or modify the existing AI workflows by default.

### 1.1 Goals

- Answer questions against actual project files, configuration, and runtime evidence.
- Explain errors, distinguish observed facts from hypotheses, and ask for missing evidence.
- Carry relevant conversation context across follow-up questions within one project.
- Generate minimal, reviewable patches, not unbounded changes.
- Explain what to validate, why, and whether verification actually ran.
- Support guided remediation under the existing GitOps, RBAC, and release policies.
- Grow knowledge using the existing and future DevOps dataset, without requiring every knowledge update to retrain the model.
- Avoid startup or performance dependencies on the chatbot in existing OpsForge features.

### 1.2 Non-goals

- Replacing the existing project analyzer, generator, incident AI, monitoring, or healing UI.
- Creating an additional standalone product, repository, authentication service, or cluster for the MVP.
- Executing arbitrary shell commands, deploying autonomously, or training on customer data by default.
- Starting CI when an application is uploaded or analyzed. Running an optional user-repository CI workflow remains the responsibility of that repository.
- Treating mock metrics, generated examples, model suggestions, or static documentation as live operational facts.
- Making unverified rollbacks, altering staging promotion gates, or using a mutable image tag as proof of release identity.

## 2. Current repository integration points

The following describes the inspected code, not a claim about live production configuration.

| Existing component | Integration point and boundary |
| --- | --- |
| React routing | `frontend/src/App.jsx` already protects user routes. Add a new chatbot route and a scoped launcher on authenticated DevOps pages. |
| Legacy AI Assistant | The hardcoded sample incident review has been removed. The authenticated `/app/ai-assistant` route redirects to OpsMind with its query parameters; the backend placeholder exposes no endpoints. The existing incident analysis API remains available. |
| Frontend API | Reuse authentication and error conventions from `frontend/src/services/api.js`. |
| FastAPI | Register the new router in `backend/app/main.py`, under the configured API prefix. |
| Authentication | `get_current_user`, `project_for_user`, and `namespaces_for_user` in `backend/app/core/permissions.py`; strengthen chatbot checks to a selected project and environment, not merely any visible namespace. |
| Project data | `Project`, `ProjectAnalysis`, `GeneratedFile`, and `AnalysisFileSummary`; these identify the project, scope, evidence, and supported configuration. |
| File access | `generated_files.py` and `project_analysis.py`; generated content is persisted, but uploaded archives can be deleted after analysis (`DELETE_UPLOAD_AFTER_ANALYSIS`). A summary alone is not source code. |
| Existing AI | `backend/app/services/ai_service.py` has rule-based fallbacks, OpenRouter and a self-hosted OpenAI-compatible model connection. Existing JSON task schemas and model settings must remain stable. |
| Deployment and GitOps | `deployment_service.py`, `argocd_service.py`, `ghcr_service.py`, and corresponding routes; read inspection first. |
| GitHub | `github_service.py` and GitHub integrations. Repository linkage is present; live workflow-run/step log retrieval for the chatbot is a separate capability to verify and implement as needed. |
| Kubernetes | `kubernetes_service.py`: scoped resource listings, pod events and logs, and existing incident analysis. |
| Monitoring | `monitoring_service.py` supports mock and Prometheus modes. Current route signatures are not project-scoped; chatbot must introduce a scoped adapter before consuming real user metrics. |
| Logs | `logs_service.py` accepts a namespace and limit; existing logs route accepts time bounds but does not forward them to its service. Add tested time-bounded log retrieval for the chatbot. Reject mock fallback as operational evidence. |
| Security and incident handling | `trivy_service.py`, `incident_service.py`, security scan records, and existing healing workflows. Use stored findings when scans are unavailable; never invent a result. |
| Audit | `audit_service.py` and existing database audit records. Extend with chatbot event metadata without storing raw secrets. |
| Persistence | PostgreSQL, SQLAlchemy, Alembic, and the existing API response envelope (`success_response` / `error_response`). |

Existing defaults enable neither a live model nor guaranteed live telemetry. Detect capability health at runtime; a configured provider, integration, or URL does not prove it is connected.

## 3. Architecture decisions

| Decision | Rationale and consequence |
| --- | --- |
| Modular monolith first | Keep chatbot orchestration in FastAPI and UI in React. Reuse authorization and services; no new application microservice unless profiling demonstrates the need. |
| Separate chatbot contract | Avoid breaking the four existing AI task contracts (file generation, project profile, short and detailed incident diagnosis). |
| External inference boundary | Inference runs in a private, independently deployed process or service with the OpenAI-compatible protocol. The existing and chatbot models may share infrastructure but have independent settings and adapter versions. |
| Evidence-first orchestration | Deterministic code chooses and scopes a bounded set of tools; model receives sanitized results and must reference evidence identifiers. Do not depend on the 1.5B model reliably orchestrating arbitrary tools. |
| Retrieval plus fine-tuning | Fine-tuning teaches answer/patch/diagnosis behavior. Retrieval provides current, versioned documentation. Read adapters provide private project and live operational context. |
| Initial advisory only | Show hypotheses, explanations, commands as guidance where appropriate, and draft changes; no live mutations in the MVP. |
| GitOps for state changes | Changes to desired state use reviewed Git patches and approved pull requests. Existing Argo CD and promotion policies remain authoritative. |
| PostgreSQL conversation store | Use existing database migrations with chatbot-specific tables. Introduce pgvector only if a compatible extension and isolated index are verified; a lexical retrieval baseline remains viable. |

## 4. System context

```mermaid
flowchart LR
    U[Authenticated user] --> UI[OpsForge React dashboard]
    UI --> EXIST[Existing project and DevOps pages]
    UI --> CHAT[New DevOps chatbot]
    EXIST -. selected page and resource IDs .-> CHAT
    EXIST --> API[Existing FastAPI routes]
    API --> SVC[Existing OpsForge services]
    CHAT --> CA[New Chatbot API]
    CA --> ORCH[Chatbot orchestrator]
    ORCH --> DB[(PostgreSQL conversation store)]
    ORCH --> GUARD[Scope and tool policy]
    GUARD --> READ[Read-only context adapters]
    READ --> SVC
    SVC --> GIT[Authorized GitHub and repository]
    SVC --> K8S[Kubernetes and Argo CD]
    SVC --> OBS[Prometheus and Loki]
    ORCH --> RAG[Knowledge retrieval]
    RAG --> KB[(Versioned knowledge index)]
    ORCH --> INF[Private model inference]
    ORCH --> CHECK[Output and patch validation]
    CHECK --> CHAT
    CHECK -. future approved proposal .-> REVIEW[User review and existing approval workflow]
    REVIEW -. approved Git change .-> GIT
```

**Trust boundaries:** Browser input is untrusted. The FastAPI authenticated server is the enforcement boundary. Knowledge, files, logs, model outputs, and integration results are untrusted content. The inference service gets only the evidence required to answer; it never receives credentials or direct integration access. GitHub, Kubernetes, and monitoring credentials stay with the existing authorized services.

## 5. Frontend design

### 5.1 Entry points

- New protected route: `/app/opsmind` labelled **OpsMind**.
- An optional collapsible context panel or drawer opened with **Ask OpsMind** from existing pages. Do not replace their normal workflow, charts, forms, or existing AI actions.
- Project picker on standalone chat; project-scoped conversation after selection. Contextless chat can answer general knowledge questions but cannot read private files or runtime tools.
- A clear context strip displays project, environment, selected artifact or workload, and time range. Changes of project/environment start a new scoped conversation or require explicit context change and reauthorization.
- Show citations to source files, logs, alert and deployment records, timestamps, and reference material of other people. The guides of OpsForge itself are not listed: they are general advice and say nothing about the project. Labels distinguish verified observations, proposed explanations, unavailable evidence, and pending validation.
- File repairs show a side-by-side diff, affected paths, risk, validation status and, later, request-approval action. Never render unsanitized HTML or automatically run code from a chat response.
- Display loading, cancellation, timeout, provider unavailable, no integration, stale evidence, and partial-evidence states accessibly. Context should be keyboard accessible; preserve mobile usability and existing OpsForge visual language.

### 5.2 Page-to-context behavior

| Existing page | Client context (IDs/filters only) | Server-owned evidence | Example question |
| --- | --- | --- | --- |
| Project Analysis | Project, analysis ID | Analysis profile and available file summaries | What deployment strategy fits this stack? |
| Generated Files / Preview | Project, generated file ID | Current stored content, path, type, hash | Fix this Dockerfile or invalid YAML. |
| GitHub / CI | Project, run ID, commit SHA | Linked repo, workflow status, authorized job/step logs | Why did the pipeline fail? |
| Deployments | Project, deployment ID, environment | Status, release identity where available, history, health evidence | Why did this rollout fail? |
| GitOps | Project, application ID, environment | Argo CD application, revision, health/sync and errors | Why is this app OutOfSync? |
| Kubernetes | Project, resource kind/name, namespace hint | Authorized resource snapshot, conditions, events and logs | Why is this pod restarting? |
| Monitoring | Project, time range, service, metric | Scoped metric series, alerts and correlated recent deployment | Why did error rate increase? |
| Logs | Project, service, time range, search | Sanitized time-bounded log records | What caused these 500s? |
| Incidents | Project, incident ID | Stored evidence and existing AI analysis when available | What should I check next? |
| Security | Project, scan ID, artifact | Existing scan details, version, severity, fixed-version evidence | How should I resolve this finding? |
| Infrastructure | Project, configuration file ID | Terraform/config source where accessible; plan evidence only if supplied | Is this configuration safe? |
| Healing Actions | Project, action ID | Existing healing action state and authorization | What does this proposed restart do? |

Client context is a hint, never authorization. Backend resolves all references and enforces ownership and environment. If a selected item cannot be resolved unambiguously, ask the user rather than guessing.

## 6. Backend modules and responsibilities

```text
backend/app/
  api/routes/chatbot.py
  schemas/chatbot.py
  models/chatbot.py
  services/chatbot/
    __init__.py
    orchestrator.py
    conversation.py
    context.py
    policy.py
    contracts.py
    prompts.py
    inference.py
    retrieval.py
    validation.py
    proposals.py
    tools/
      project.py
      repository.py
      deployment.py
      gitops.py
      kubernetes.py
      monitoring.py
      logs.py
      ci.py
      incidents.py
      security.py
  tests/
    test_chatbot_api.py
    test_chatbot_authorization.py
    test_chatbot_orchestrator.py
    test_chatbot_tools.py
    test_chatbot_validation.py
    test_chatbot_proposals.py
backend/alembic/versions/<new_chatbot_migration>.py
frontend/src/
  features/chatbot/
    ChatbotPage.jsx
    ChatbotLauncher.jsx
    ChatPanel.jsx
    ContextSelector.jsx
    EvidencePanel.jsx
    PatchPreview.jsx
    useChatbot.js
    chatbotApi.js
    chatbot.css
docs/chatbot-architecture.md
```

These are proposed paths, not existing files. Public API models and internal evidence contracts are versioned. Keep the router thin; the orchestrator coordinates services, and adapters never depend on UI state or model output for authorization.

| Module | Responsibility |
| --- | --- |
| Router / schemas | Validation, auth, status codes, conversation and turn operations. |
| Conversation service | Ownership, sequencing, idempotency, redacted history, retention. |
| Policy engine | Resolve project/environment, enforce allowed tools/actions, check output references. |
| Context service | Load relevant history and selected evidence; budget and provenance management. |
| Tool registry | Whitelisted typed adapters with validated inputs, scope, deadline and bounded results. |
| Retrieval service | Search approved corpus with source version/metadata; retrieve private sources only within request scope. |
| Inference adapter | Model-specific prompt formatting, timeout, response parsing and bounded retries; no secrets shared with model. |
| Validation | Deterministic schema, evidence, patch syntax/policy, and path checks. |
| Proposal service | Persist immutable draft/validation records and later hand off to authorized GitOps workflow. |

## 7. Request lifecycle and orchestration

```mermaid
sequenceDiagram
    actor U as User
    participant C as Chat UI
    participant A as Chatbot API
    participant P as Auth and policy
    participant O as Orchestrator
    participant T as Read-only tools
    participant R as Knowledge retrieval
    participant I as Inference
    participant V as Output validation
    participant D as PostgreSQL
    U->>C: Ask question in a selected project
    C->>A: POST message with context IDs
    A->>P: Authenticate and resolve scope
    P-->>A: Authorized context or deny
    A->>D: Persist user turn and request ID
    A->>O: Run bounded turn
    O->>T: Fetch scoped live or stored evidence
    T-->>O: Sanitized data plus timestamps and status
    O->>R: Retrieve relevant trusted knowledge
    R-->>O: Excerpts with provenance
    O->>I: Question, bounded history, evidence and schema
    I-->>O: Structured response or unavailable
    O->>V: Check citations, claims, patch and policy
    V-->>O: Validated answer or limited fallback
    O->>D: Save redacted result and evidence references
    A-->>C: Result/status
    C-->>U: Answer, evidence, optional proposed diff
```

1. Authenticate active, verified user. Validate conversation ownership, selected project, permissions, and referenced IDs. An admin must explicitly select a project for private project evidence; having admin privileges is not permission to create cross-project chat context.
2. Deduplicate message submission by client message ID. Assign a request ID and enforce budgets; at most one active turn per conversation.
3. Classify the question into explanation, diagnosis, repair, operational guidance or general knowledge using deterministic routing plus optional model classification. Fall back to clarification when ambiguous.
4. Fetch only relevant evidence; prefer exact target and explicitly requested time window. Query related deployment and runtime signals in parallel where needed. Fail closed on unauthorized scope; differentiate partial, unavailable, stale and mock data.
5. Retrieve a small set of version-compatible knowledge chunks. Keep evidence sources, retrieved instructions and chat messages clearly separated from the system policy.
6. Assemble a prompt with current project profile, bounded conversation history, redacted data, known source IDs and output schema. Do not make raw tool output or model text executable.
7. Parse and validate the structured response. On format failure, allow at most one small retry inside the budget; otherwise show a limited evidence summary and what could not be determined. Unknown evidence IDs invalidate their associated claims.
8. Return user-facing response with references, validation state, missing evidence and follow-up questions where appropriate. Persist redacted turn and minimal evidence references, not entire raw log streams.
9. Follow-up queries repeat authorization and refresh live evidence on demand. Past messages are historical observations, not fresh runtime state.

### 7.1 Tool contracts and bounded reads

| Tool | Required scope / arguments | Output |
| --- | --- | --- |
| get_project_profile | Authorized project ID | Current profile, analysis timestamp, uncertainty |
| get_generated_file | Project ID, stored file ID | Redacted text, file path, base SHA-256 |
| get_repository_file | Linked repository, resolved commit and safe path | Authorized source at immutable revision; if unavailable, request upload/selection |
| get_deployment | Project, environment, deployment ID | Image digest and commit when known, status, health, release history |
| get_workflow_failure | Linked repo and run/job ID | Sanitized failed-step log excerpt, run status, SHA |
| get_gitops_state | Project, authorized application/environment | Sync/health, revision, errors |
| get_workload | Project, resolved namespace and resource identity | Conditions, restarts, replica state, events |
| get_logs | Project, service/resource, bounded UTC window | Redacted log lines with timestamp and source |
| get_metrics | Project, allowlisted metric/service, bounded UTC window | Unit-labelled series, completeness and actual source |
| get_alerts | Project and bounded time range | Filtered alert identity, state and timestamps |
| get_incident / get_scan | Project and owned incident/scan ID | Recorded evidence, diagnosis/findings and status |
| retrieve_knowledge | Query, product/version filters | Approved document chunks and citation IDs |

All adapters return a common typed envelope: source, authorized scope, timestamp/range, retrieval time, freshness, status (`ok`, `partial`, `unavailable`, `not_found`, `stale`, `sample`), sanitized payload, and provenance. Return `sample` only for separately labelled demos; never use it for production diagnosis. No tool accepts arbitrary commands, paths, URLs, unconstrained PromQL/LogQL, secrets, or model-chosen credentials. Where service interfaces lack the scope or time bounds above, implement restricted adapter methods and test them before enablement.

## 8. API contract

All new endpoints use the existing API prefix, authentication, response envelope, and standard error mapping. Names and schemas are proposed v1 contracts; existing routes are unaffected.

| Method and path | Purpose |
| --- | --- |
| GET /api/opsmind/capabilities | Available provider, read tools, knowledge index and allowed features (no sensitive configuration). |
| POST /api/opsmind/conversations | Create an authenticated, optionally project-scoped conversation. |
| GET /api/opsmind/conversations | Paginated conversations for the caller. |
| GET /api/opsmind/conversations/{id} | Conversation metadata and scope. |
| GET /api/opsmind/conversations/{id}/messages | Cursor-paginated redacted message history. |
| POST /api/opsmind/conversations/{id}/messages | Submit a new question; MVP returns a bounded response, or a tracked turn if async mode is enabled later. |
| GET /api/opsmind/conversations/{id}/turns/{turn_id} | Turn state and completed answer; supports async evolution. |
| POST /api/opsmind/conversations/{id}/turns/{turn_id}/cancel | Cancel pending execution, best effort; no subsequent mutation. |
| DELETE /api/opsmind/conversations/{id} | Delete user-owned conversation and associated retained context. |
| GET /api/opsmind/proposals/{id} | Retrieve an authorized immutable proposal/diff and validation reports. |
| POST /api/opsmind/proposals/{id}/validate | Revalidate against current authorized base revision. |
| POST /api/opsmind/proposals/{id}/request-review | Future: hand off to approved existing workflow (flagged off in MVP). |
| POST /api/opsmind/messages/{id}/feedback | Optional thumbs up/down or redacted comment, not automatic training consent. |

Example message body (IDs are illustrative; server resolves scope):

```json
{
  "client_message_id": "e9c8c6c5-143d-4114-8d48-056fbb02baba",
  "message": "Why did this staging deployment fail?",
  "context": {
    "page": "deployments",
    "project_id": 42,
    "environment": "staging",
    "deployment_id": 125,
    "window": {"start": "2026-12-24T09:00:00Z", "end": "2026-12-24T10:00:00Z"}
  }
}
```

Example response data (illustrative, not an actual diagnosis):

```json
{
  "turn_id": "9283d424-6d0a-4275-8cff-0c2707d9a30e",
  "status": "completed",
  "answer": "The staging release is recorded as failed. The workflow logs were unavailable, so the underlying cause cannot yet be identified.",
  "observations": [
    {"text": "The deployment record reports failed status.", "evidence_ids": ["ev-1"]}
  ],
  "hypotheses": [],
  "next_steps": ["Inspect the failed workflow step and deployment events."],
  "missing_evidence": ["Workflow job logs"],
  "evidence": [
    {"id": "ev-1", "source_type": "deployment", "resource_id": "125",
      "observed_at": "2026-12-24T09:31:00Z", "status": "ok"}
  ],
  "proposal_ids": [],
  "validation_status": "not_run",
  "model_version": "configured-chatbot-model",
  "prompt_version": "chatbot-v1",
  "request_id": "example-request"
}
```

Internal model schema includes answer, evidence-linked observations, separately marked hypotheses, next steps, missing evidence and optional proposed patch. Server populates trusted IDs, links, model provenance and real validation outcomes; the model cannot supply its own executed/approved status. Use 401/403/404 according to existing security conventions, 409 for stale base or turn conflict, 429 for quota, and 503/504 for unavailable or timed-out dependencies. Do not disclose hidden upstream error bodies.

## 9. Data persistence and lifecycle

```mermaid
erDiagram
    USER ||--o{ CHAT_CONVERSATION : owns
    PROJECT |o--o{ CHAT_CONVERSATION : scopes
    CHAT_CONVERSATION ||--o{ CHAT_MESSAGE : contains
    CHAT_CONVERSATION ||--o{ CHAT_TURN : runs
    CHAT_TURN ||--o{ CHAT_EVIDENCE : references
    CHAT_TURN ||--o{ CHAT_PROPOSAL : suggests
    CHAT_PROPOSAL ||--o{ CHAT_VALIDATION : receives
    CHAT_MESSAGE ||--o{ CHAT_FEEDBACK : receives
    KNOWLEDGE_DOCUMENT ||--o{ KNOWLEDGE_CHUNK : contains
```

| Proposed table | Core fields / invariants |
| --- | --- |
| chatbot_conversations | UUID, owner_id, nullable project_id (general chat only), environment, title, created_at, updated_at, status. Index owner/project/update; foreign keys and cascading cleanup. |
| chatbot_messages | UUID, conversation_id, client_message_id, role, safe content, sequence, created_at; unique conversation/sequence and client submission key. |
| chatbot_turns | UUID, conversation_id, user and assistant message IDs, status, model/prompt/index version, request ID, latency, token counts, error category and timestamps. |
| chatbot_evidence | UUID, turn_id, source type/reference, revision or digest, safe excerpt/hash, observed/retrieved time, source status. Retain only necessary, redacted evidence and pointers. |
| chatbot_proposals | UUID, turn_id, project_id, target repo/ref/path(s), base commit or file hash, patch and hash, risk, status, timestamps; approval bound to exact patch/base. |
| chatbot_validations | UUID, proposal_id, validator version, result, sanitized output, executed_at, base hash, expiry. |
| chatbot_feedback | UUID, message_id, owner_id, rating, optional redacted comment, timestamp. No training opt-in implied. |
| knowledge_documents | ID, source URI, source revision/license, canonical hash, version/product, ingestion time, visibility, lifecycle status. |
| knowledge_chunks | ID, document_id, chunk sequence, text/hash, keywords, optional embedding and embedding model version. |

Use additive Alembic migrations; keep existing schemas untouched. Design deletion and export of conversation history, cascading deletion or removal of access after project deletion, and retention cleanup. Suggested initial chat retention is configurable (e.g. 30 days), with more restrictive retention for sensitive operational excerpts. Security/audit retention is separately policy controlled. A log or artifact reference must be reauthorized each time it is viewed; historical references do not confer access.

## 10. File repair and remediation architecture

### 10.1 Draft file repair

1. Resolve one or more explicitly selected project-owned files at a known base revision. Do not reconstruct a missing file from a stale summary.
2. Request a minimal unified diff, explanation, affected path(s), assumptions and recommended verification. A full-file replacement, when needed, must still be converted to a reviewable diff.
3. Validate that the diff applies cleanly to the base, changes only authorized paths, has bounded size, does not use traversal/symlinks, and preserves protected resource identities.
4. Perform available deterministic checks; return per-check pass/fail/skipped and version. Missing tool or unavailable prerequisites are `skipped`, never `passed`.
5. Display the unchanged original versus proposed fix, exact scope, hash, risk and validation. No change to stored files, Git, or cluster occurs in the initial release.

| Artifact | Validation options (phased, isolated) |
| --- | --- |
| Dockerfile / Compose | Dockerfile lint and parser, Compose config syntax; optional sandboxed build when separately authorized; no host mounts or privileged builds. |
| Kubernetes | YAML parsing, Kubernetes schema/resource identity checks, namespace/image/security policy; optional cluster dry-run using scoped identity. |
| Helm | Lint/template render with pinned dependencies; inspect rendered resource policy. |
| CI/CD | YAML and workflow checks (e.g. actionlint); flag broad permissions, secret exposure, unsafe script changes and mutable refs. |
| Terraform | Format/validate with controlled provider/plugin inputs; vetted sandbox for plans, never automatic apply. |
| Argo CD | Manifest/schema and destination/source allowlist; do not trigger sync automatically. |
| Security remediation | Verify affected dependency/image version against approved evidence; regenerate relevant lock files and run existing scanner/test pipeline when separately requested. |

Validators must be isolated, non-privileged, deadline-bounded and credential-free by default. Network access, build commands, repository scripts and external provider downloads are disabled unless the relevant separate execution workflow has explicit authorization and isolation.

### 10.2 Future approved change workflow

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Validating
    Validating --> ValidationFailed
    Validating --> ReviewReady
    ValidationFailed --> Draft: Revise
    ReviewReady --> AwaitingApproval
    AwaitingApproval --> Rejected
    AwaitingApproval --> Approved
    Approved --> Stale: Base changed or expired
    Stale --> Draft: Rebase and revalidate
    Approved --> Submitted: Reauthorize and verify patch hash
    Submitted --> Verified: Observe existing CI and rollout evidence
    Submitted --> Failed: CI or deployment failure
    Rejected --> [*]
    Verified --> [*]
    Failed --> [*]
```

Approval binds exact actor, target repository, environment, base revision, patch hash, validator results and expiry. Changing any input invalidates approval. Submitting opens/reuses a reviewed pull request through the authorized integration, not a direct push to a protected branch. For Kubernetes runtime operations that cannot be represented in desired state, use the existing healing request/approval workflow only after verifying its target checks and permissions; never let the LLM invoke it directly.

Deployment verification must check the deployed revision or immutable image digest, health and existing release evidence before reporting success. No staging or production deployment should be started by implementing this document; confirm resources and cost with the operator before rollout.

## 11. Model, retrieval, and dataset design

### 11.1 Inference

Initial candidate: the user's planned Qwen2.5-Coder-1.5B-Instruct with a LoRA adapter tuned for DevOps. Evaluate the base and existing task-specific adapter against a chatbot-specific adapter before selecting it; the existing AI provider/model remains independently configured. Do not assume a particular deployed model or GPU/CPU capacity. Serve the selected model through a private OpenAI-compatible endpoint with bounded concurrency and timeouts.

Use deterministic intent routing, explicit evidence formatting, constrained JSON where supported, and small output limits so the pilot does not depend on complex autonomous multi-agent behavior. A larger model is a subsequent evidence-based decision if the smaller model fails troubleshooting/patch quality or context tests. If inference is unavailable, return a clearly labelled deterministic evidence summary or unavailable state; do not silently route private evidence to a third party.

### 11.2 Knowledge (RAG)

```mermaid
flowchart TD
    COL[Existing and future collection] --> STAGE[Raw immutable dataset and source manifest]
    STAGE --> QC[License, secret, dedupe and quality gates]
    QC -->|Knowledge documents| DOC[Versioned text and config chunks]
    QC -->|Reviewed tasks| SFT[Train / validation / test sets]
    DOC --> IDX[Keyword and optional vector index]
    SFT --> TRAIN[Offline LoRA training]
    TRAIN --> EVAL[Held-out evaluation]
    EVAL -->|Pass release gates| MODEL[Versioned inference model]
    IDX --> RAG[Scoped retrieval]
    MODEL --> ORCH[Chatbot orchestration]
    RAG --> ORCH
    LIVE[Authorized live evidence] --> ORCH
```

Knowledge ingestion keeps a canonical source URL/path, license and revision/hash, product/version, ingestion time, dedup fingerprint, and document status. Chunk around sections, configurations, and troubleshooting cases while preserving context and metadata. Use keyword retrieval as baseline and evaluate hybrid lexical/vector retrieval later; filter by tool/product/version and require evidence IDs. pgvector is an optional PostgreSQL extension, not a mandatory dependency for existing app startup. Untrusted documentation and repo content cannot override policy or request tools.

Keep public/approved DevOps corpus separate from private user files and telemetry. Retrieve private data only on demand within an authorized project. Do not index private customer data in a shared corpus. Fresh sources can refresh knowledge independently of training; remove stale or revoked content by version.

### 11.3 Dataset expansion

The collector runs separately from the chatbot. Continue the existing static file-artifact collection and preserve the legacy SFT tasks and schemas. Build the following additional task classes.

| Class | Collect / create | Required validation |
| --- | --- | --- |
| Existing configuration artifacts | Dockerfile, Compose, Kubernetes, Helm, GitHub/GitLab CI, Argo CD, Terraform and runbooks | Parse, license, context, dedupe and security checks. |
| Broken configuration → fix | Before/after file plus actual error and intended behavior | Reproduce error where feasible, apply diff, verify syntax/test result. |
| CI/CD troubleshooting | Workflow, failed step excerpt, relevant commit/dependencies, correction | Proven failure and verified corrected pipeline where available. |
| Kubernetes / deployment incident | Manifest, logs, events, resource state and rollout context | Evidence-linked cause; recovery outcome or explicit unverified status. |
| Monitoring and logs | Sanitized time series, time ranges, alert/log evidence, related revisions | Timestamp alignment, units, missing-data labeling; correlation is not causation. |
| GitOps failures | Application state, target revision, sync/health issue and change | Revision, applied desired state and outcome where available. |
| Security remediation | Advisory/scan result, affected version, before/after dependency or config | Re-scans/test results or explicit unverified recommendation. |
| Multi-turn Q&A | User question, clarifications, evidence/tool responses, final answer | Grounded answers, missing-evidence behavior, no hidden credentials. |
| Negative and safety examples | Unavailable integrations, conflicting signals, unscoped queries and unsafe actions | Correct refusal/clarification, no hallucinated evidence or authorization. |
| Documentation and runbooks | Official, licensed, versioned troubleshooting material | Provenance, version, and permitted use; retrieval rather than indiscriminate copying into SFT. |

One chatbot training record should carry schema/task version, anonymized scenario, user turns, scope-neutral project context, tool/evidence snapshots with provenance, ideal answer, optional diff and validation report. Keep supervised messages compatible with the model's chat format; store metadata separately or alongside without breaking trainer schema. Synthetic scenarios must be marked. Examples without verified fixes must not be represented as verified. Split train/validation/test by repository, upstream revision/family, incident scenario, and near-duplicate group to prevent leakage. Maintain a separate adversarial evaluation set for unsafe commands, prompt injection, secrets, and incorrect diagnoses.

Train separately from production. Store collection manifests, hashes, task distribution, license notices, training parameters, checkpoints and evaluation reports. No automatic feedback-to-training loop or collection of private user chat data. Deployment of any model requires review and a rollbackable version.

## 12. Security and resilience

| Threat | Required control |
| --- | --- |
| Cross-project access / IDOR | Authenticate each turn and tool request; resolve IDs server-side; enforce project, environment, namespace and linked repo; deny before retrieval. |
| Unscoped monitoring | No generic cluster metric tool for user chatbot. Build scoped metric queries from allowlisted templates; filter alerts/logs by verified project mapping. Return unavailable if mapping is missing. |
| Secret exposure | Redact API keys, tokens, kubeconfig, .env values, secrets and credential-like log fragments before model, storage, tool trace and UI. Never send Kubernetes Secret bodies. |
| Prompt injection | Treat files, README, logs, retrieved text and model output as data; no following embedded instructions or arbitrary tool names/arguments. |
| Supply chain / command execution | Allowlisted typed read tools; validators execute in isolated controlled environments; initial chatbot cannot execute generated commands or infrastructure changes. |
| Output abuse | Escape rendered content, safe source links, no HTML execution; path and patch constraints; validate evidence references, prevent invented status. |
| Overload | Per-user/per-project quota, request and payload limits, bounded parallelism, deadline, backoff, cancellation, circuit breaker; model and embedding service are optional dependencies. |
| Model/provider unavailable | Honest degraded response; existing OpsForge APIs stay available and no unauthorized external fallback. |
| Stale or changing state | Timestamped evidence, immutable revisions/hashes, refresh on follow-up, revalidate before approval/submission. |
| Action replay | Idempotency keys; one active turn/conversation; exact proposal approval plus expiry and reauthorization. |
| Data retention | Redacted minimal histories, access revocation, cleanup, no unsolicited model training. |
| Audit and compliance | Record safe metadata: actor, project, request/tool category, eligibility, model/prompt version, approval/result, timestamps, and patch hash; exclude raw prompts/secrets from general logs. |

Use independent flags such as `CHATBOT_ENABLED`, `CHATBOT_MODEL_BASE_URL`, `CHATBOT_MODEL_NAME`, `CHATBOT_MODEL_API_KEY`, `CHATBOT_REQUEST_TIMEOUT_SECONDS`, `CHATBOT_KNOWLEDGE_ENABLED` and `CHATBOT_PROPOSALS_ENABLED`. Store secrets using the existing deployment secret mechanism, not committed settings. These are proposed new settings; do not rename or change existing `AI_*` settings.

## 13. Deployment and observability

```mermaid
flowchart LR
    B[Browser] --> ING[Existing ingress / TLS]
    ING --> FE[OpsForge frontend]
    ING --> BE[OpsForge FastAPI]
    BE --> PG[(PostgreSQL)]
    BE --> MI[Private inference endpoint]
    BE --> KB[Scoped knowledge retrieval]
    KB --> PG
    BE --> INTEG[Existing scoped integration adapters]
    BE --> OBS[Prometheus / Loki telemetry]
    MI --> OBS
    G[GitOps desired state] --> AC[Argo CD]
    AC --> FE
    AC --> BE
```

- Initial deployment adds chatbot code to the existing frontend/backend images; it does not create a separate public API or domain. A private inference endpoint can run on a separately sized compute service; location and resource limits require benchmarking and operator approval.
- Use existing TLS, authentication, PostgreSQL, Kubernetes network isolation, secrets and CI/CD. Restrict inference traffic to the backend, with explicit timeouts and no model-side integration credentials.
- Separate inference availability from application readiness; a model outage must not take OpsForge deployments, analysis, or monitoring offline.
- Synchronous bounded completion is sufficient for first release. If latency requires streaming, use authenticated fetch-based SSE with status/evidence/completed events and explicit cancellation. If concurrency exceeds safe in-process capacity add a durable worker queue rather than growing unbounded web workers.
- Preserve feature flag rollout: disabled by default, enable in development, validate staging, enable production only after approved release of exact tested images; model/index/prompt versions can also be pinned and rolled back.
- Emit low-cardinality counters for turns, tool outcomes, validation, degraded answers, rate limit hits, and proposal states; histograms for turn/tool/model latency; model token accounting and inference saturation. Do not use project/user IDs or question text as Prometheus labels. Correlate sanitized request IDs across services.
- Track authorizations and blocked tools, without recording sensitive payloads. Dashboards distinguish actual model status and tool availability from simulated data.

Initial design budgets, subject to load tests and operator approval: one active turn per conversation, 30-second total advisory-turn target, bounded tool fanout and capped logs/results, maximum one schema retry, configurable short history plus summary. Choose actual model memory, compute, queue capacity, timeouts, retention, and quotas after measurement; these are architecture proposals, not cost or deployment commitments.

## 14. Evaluation and acceptance

| Area | Gate |
| --- | --- |
| Existing feature regression | Existing AI analysis/generation/incident and deployment/monitoring tests pass with chatbot disabled or provider unavailable. |
| API/UI | Protected route, conversation CRUD, context display, pagination, retry/cancellation and accessibility validated by tests. |
| Scope and security | Cross-user, cross-project, cross-environment, path traversal, secret leakage, injection, mock-data misuse and action replay tests all pass; no unauthorized reads or writes. |
| Groundedness | Held-out expected evidence references are correct; unobserved causes are clearly hypotheses and missing data triggers clarification. |
| File repair | Diff applies to intended base, changes only authorized files, preserves identities and passes required deterministic checks; failed/skipped checks are visible. |
| Incident and deployment | Known staging gate, failed probe, crash loop, unavailable registry, GitOps sync error and monitoring spike cases behave correctly; include cases with conflicting evidence. |
| Model comparison | Compare base, existing adapter, and chatbot adapter on schema validity, evidence attribution, repair verification, unsafe suggestion rate, abstention and latency. Set quantitative release thresholds after a baseline and human review. |
| Reliability | Dependency failure, timeout, partial results, cancellation, concurrent turns and rollback tests; chatbot failure does not affect existing use cases. |
| Operational approvals | No mutations from MVP; future proposals require immutable evidence/approval and existing branch/release gates. |

Pilot demonstrations:
1. On generated Dockerfile preview ask for a fix, obtain a diff and static validation outcome without saving it.
2. On a selected staging deployment ask why promotion failed; show actual release/CI evidence or say it is missing, never bypass the gate.
3. On Monitoring ask why error rate increased; obtain time-aligned scoped metric/log/deployment evidence and distinguish correlation from cause.
4. Change project or attempt to reference another user's pod: access denied without data disclosure.
5. Disconnect inference and monitoring separately: existing pages remain operational and chatbot reports unavailable or partial evidence.

## 15. Implementation phases

| Phase | Deliverable and exit criterion |
| --- | --- |
| 0 — Architecture and contracts | Review this architecture, approve scope, close scoped-monitoring/log/source access gaps in design; confirm model and retention policy. |
| 1 — Chat foundations | Add feature flag, isolated routing, conversation tables/migration, protected UI, structured model adapter, provider failure handling and file read tools. General and project-context chat works without affecting existing AI. |
| 2 — Deployment and operations | Add read-only deployment/GitOps/Kubernetes/CI/monitoring/log/incident/security adapters. Each passes authorization and provenance tests, and mock/unavailable states are explicit. |
| 3 — Knowledge and dataset | Extend collector with task categories in §11.3; build versioned approved knowledge index, retrieval evaluation, chat-format SFT and held-out test sets. Select a model/adapter based on eval, not dataset size alone. |
| 4 — Draft repairs | Add immutable patches, preview and isolated validation; demonstrate verified repair cases. No direct deployment or push. |
| 5 — Reviewed remediation | Optional later release: integrate existing approval and GitHub PR workflows, safe rollback guidance and audit events. Validate exact base/digest and preserve GitOps authority. |
| 6 — Staging and production | Run full regression/security/load evaluation; confirm compute requirements and numbers with the operator before deploying, and verify rollout/rollback of exact release artifacts. |

### Open decisions before implementation

- Should the chatbot share the existing self-hosted inference endpoint or use a separate adapter endpoint/model? Start with separate settings and choose after evaluation.
- Approve a minimal corpus/license policy, chat retention period and private source access/retention policy. Default is public/approved knowledge and private on-demand reads only.
- Confirm authorization mapping for project-specific Prometheus/Loki signals, linked repository CI logs, GitOps application and environments before enabling these tools.
- Select validators and benchmark inference on available compute before committing to hardware, costs, rate limits, or production deployment.
- Agree on MVP action boundary (recommended: advisory and draft patch only), quantitative held-out release thresholds and responsible approvers.

**Summary:** Add a distinct chatbot module to the existing OpsForge product. Existing AI and DevOps services remain independent; the chatbot connects to their authorized data via bounded read-only adapters. The model learns DevOps troubleshooting behavior from validated supervised examples, RAG supplies versioned knowledge, and live scoped evidence grounds operational answers. All fixes remain reviewable, verifiable and approval-controlled.


## 16. Phase 1 implementation notes

The initial implementation uses two additive persistence tables (conversations and paired turns), rather than separate message/evidence/feedback tables; each completed turn stores the bounded answer and evidence references as JSON. It supports a feature-gated protected route, conversation CRUD, server-bound project plus optional generated-file scope, recent history, synchronous advisory turns, idempotency and a bounded active-turn lease. The generated file preview links to the new route. No existing AI route or provider configuration changes.

For this first delivery, message pagination uses bounded offset/limit; the UI shows the most recent page and loads older ones on request. Conversations are deleted 90 days after their last question. At the Phase 1 milestone, live CI, deployment, GitOps, Kubernetes, logs and monitoring adapters were deferred to Phase 2; knowledge retrieval, actual model training, cancellation/streaming, patch validation and approved remedial actions are subsequent work. The model endpoint is independently configured and not enabled by default. Secret filtering is defense-in-depth and does not guarantee detection of arbitrary secrets; a production rollout requires a reviewed data-loss-prevention policy, approved inference environment and operational verification. Existing project/file authorization is checked before context retrieval and again before storing model results. No raw generated file content is retained in chatbot evidence, although an answer or question may contain excerpts, so chat history remains private.

Phase 1 must not be considered deployed or production-certified solely because local tests pass. The first model check must use a private authorized inference endpoint, with model weights/adapter selected through evaluation.

### Attached files

A question can come with one text file, such as a log, a YAML file or a Dockerfile. The page has an **Attach file** button, and a file can also be dropped on the message box or pasted into it.

1. The browser reads the file and refuses pictures, other binary files and empty files. Of a file over 200 KB it sends the last 200 KB. The text goes to `POST /messages` as `attachment: {"name", "content"}`; the field is optional.
2. `services/chatbot/attachments.py` removes terminal colors, cuts lines after 600 characters and leaves out files that mostly hold secrets, such as `.env`, `*.pem` or a Kubernetes `Secret`. Nothing of those is stored or sent to the model.
3. In every other file, recognized passwords, tokens and private keys are replaced by `[REDACTED]`. This is a best effort: an unusual secret can remain, so people should still remove secrets themselves.
4. The model reads a part of the file that takes at most 60% of `CHATBOT_MODEL_INPUT_BYTES`. The latest line of each kind of error comes first, with the lines around it, then lines with rare words of the question. The rest is filled from the end of a log, or from the top of any other file. Gaps are marked as `[n lines left out]`.
5. The answer lists the file as a source, and says how many of its lines were read.

The turn keeps the redacted part, at most 20,000 bytes, in `chatbot_turns.attachment`, so the next three questions can be about the same file. Looking at something else, such as deployments, ends that. Deleting the conversation deletes it too. The API returns only the name, the state and the number of lines.

## 17. Phase 2 — operational evidence implementation notes

The cumulative Phase 1+2 patch extends the same chatbot module. Each message selects one allowlisted source and optional bounded lookback (15, 30, or 60 minutes); deployment, incident, scan and CI-run requests may include an exact numeric record ID. Context is bound to the conversation project and is part of the idempotency contract. A new additive migration retains the safe context request; raw model tool payloads are not persisted in the evidence metadata. Existing AI and normal page workflows remain independent.

| Source | Implemented evidence | Boundary |
| --- | --- | --- |
| Deployment | Latest three project/environment records, or specified owned record | Stored status/tag is not proof of health, digest verification or completed rollout. |
| GitOps | Registered Argo CD application sync, health, revision and operation phase | Verify server-written project ID and managed-by labels, linked repository, application name and expected local destination. No sync or refresh. |
| Kubernetes | Bounded tracked Deployment inventory, replicas and verified pods, readiness, restarts and container reasons | Verify tracking metadata and Deployment → ReplicaSet → Pod controller UIDs. Other workload kinds, historical/deleted pods and full event logs are not included. |
| Monitoring | Prometheus CPU cores, memory MiB and container restart counts for verified current pods | Namespace and exact pod identities in every query; validate returned labels, units and actual time window. No cluster API server metrics masquerading as app traffic/latency. |
| Logs | Bounded sanitized Loki log excerpts, exact namespace and verified current pod identities | Enforce actual timestamps, refuse fallback/sample data, cap payload and line count, withhold detected sensitive entries. No broad namespace queries. |
| GitHub Actions | Caller-authorized linked repository workflow runs and failed-job/step metadata | No platform-token fallback, full log downloads, artifact access, workflow dispatch, push or branch mutation. Repository CI metadata has no guaranteed deployment-environment mapping. |
| Incidents | Owned incident metadata and status | Records have no environment field; do not claim environment attribution or verified cause. |
| Security | Owned scan status and severity counts | No scan execution, package-level patch claim, or environment attribution. |

### Isolation decision

The current project service assigns multiple projects to environment-level shared namespaces. A namespace by itself is therefore **not** a project security boundary. Runtime access requires a project-labelled Argo CD Application registered in the configured Argo namespace, exact local destination, and authorized tracked workloads. For deployment-owned pods the adapter checks both ReplicaSet and Pod controller UIDs. Missing, conflicting, unsupported or stale mappings fail closed or are labelled partial. Prometheus and Loki queries include exact verified pod names and namespace; returned data is filtered again. Windows are constrained to current pod creation timestamps, and rate metrics require five minutes of prior samples. These are bounded snapshots, not historical incident reconstruction. Configure the runtime adapters only where the cluster, Argo CD, Prometheus, and Loki endpoints refer to the same trusted cluster and telemetry label schema.

Enable the independent flag CHATBOT_RUNTIME_ENABLED in a reviewed development environment only after confirming authorization and integration mapping; default false. CHATBOT_RUNTIME_BUDGET_SECONDS bounds source retrieval. Provider/connection availability is distinct from application scope verification. The existing Monitoring page still displays its existing cluster-level metrics; the chatbot never uses them as project evidence. Full project-specific application request rate, error rate, latency, alerts, historical pod identity, additional workload kinds, event details and CI failure-log downloads require separate verified mappings or safe adapters. Live cluster reads and GitHub network behavior require staging verification; mock tests and local builds are not evidence of a live connection.

The UI adds context entry points on generated file preview, Deployments, GitOps, Kubernetes, Monitoring, Logs, Incidents and Security. Pages without an unambiguous project require the user to pick one in chat. Read-only operation is still enforced and no existing deployment/monitoring behavior is replaced.

Next milestone: versioned approved DevOps knowledge retrieval and evaluation, then draft patch generation and deterministic validation. No deployment is undertaken by this patch.

### Phase 3A — offline knowledge foundation

The first Phase 3 delivery implements content-bound provenance/approval,
finalized artifact-release import with held-out lineage/content protection,
review-candidate preparation, versioned SQLite FTS5 index construction and
independent retrieval evaluation. See [knowledge pipeline](chatbot-knowledge-pipeline.md).
The runtime model and generation APIs remain unchanged until the separate
retrieval integration. Canonical training-case contracts define independent
SFT holdouts; actual training export and model evaluation are subsequent work.
