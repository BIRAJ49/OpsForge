# API route index

Inventory from the current FastAPI router decorators under `backend/app/api/routes/` with the default `/api` prefix. For request/response schemas, use the running backend OpenAPI (`http://localhost:8000/docs` or `/openapi.json`). Access below is the direct route dependency, not a complete authorization policy; ownership, data scope, request validation and downstream connector checks also apply.

Health endpoints are registered directly in `backend/app/main.py`: `GET /api/health`, `GET /api/health/live`, `GET /api/health/ready`, and `GET /metrics` (internal). The AI-assistant router is an extension point and has no direct routes.

## Admin

Source: [`admin.py`](../backend/app/api/routes/admin.py)

| Method | Path | Direct access |
| --- | --- | --- |
| GET | `/api/admin/users` | Admin |
| PATCH | `/api/admin/users/{user_id}/role` | Admin |
| PATCH | `/api/admin/users/{user_id}/disable` | Admin |
| PATCH | `/api/admin/users/{user_id}/enable` | Admin |
| GET | `/api/admin/projects` | Admin |
| GET | `/api/admin/deployments` | Admin |
| GET | `/api/admin/incidents` | Admin |
| GET | `/api/admin/audit-logs` | Admin |
| GET | `/api/admin/system-health` | Admin |
| GET | `/api/admin/settings` | Admin |
| GET | `/api/admin/stats` | Admin |
| GET | `/api/admin/system-usage` | Admin |

## Audit Logs

Source: [`audit_logs.py`](../backend/app/api/routes/audit_logs.py)

| Method | Path | Direct access |
| --- | --- | --- |
| GET | `/api/audit-logs` | Admin |

## Auth

Source: [`auth.py`](../backend/app/api/routes/auth.py)

| Method | Path | Direct access |
| --- | --- | --- |
| POST | `/api/auth/register` | No bearer dependency (see route) |
| POST | `/api/auth/login` | No bearer dependency (see route) |
| POST | `/api/auth/refresh` | No bearer dependency (see route) |
| POST | `/api/auth/logout` | Authenticated |
| POST | `/api/auth/verify-email` | No bearer dependency (see route) |
| POST | `/api/auth/resend-verification-code` | No bearer dependency (see route) |
| POST | `/api/auth/forgot-password` | No bearer dependency (see route) |
| POST | `/api/auth/reset-password` | No bearer dependency (see route) |
| POST | `/api/auth/verify-reset-code` | No bearer dependency (see route) |
| GET | `/api/auth/me` | Authenticated |

## Deployments

Source: [`deployments.py`](../backend/app/api/routes/deployments.py)

| Method | Path | Direct access |
| --- | --- | --- |
| POST | `/api/projects/{project_id}/deploy` | Authenticated |
| GET | `/api/projects/{project_id}/deployments` | Authenticated |
| GET | `/api/deployments/{deployment_id}` | Authenticated |
| POST | `/api/deployments/{deployment_id}/refresh` | Authenticated |
| POST | `/api/deployments/{deployment_id}/restart` | Authenticated |
| POST | `/api/deployments/{deployment_id}/rollback` | Authenticated |
| POST | `/api/deployments/{deployment_id}/scale` | Authenticated |

`deploy` needs `confirmed: true`. On its own it asks Argo CD to sync the reviewed
Git revision. With `image_tag`, or with `workload` and `replicas`, it opens a pull
request instead. `refresh` follows either kind until Argo CD confirms the result.
`restart`, `rollback` and `scale` always answer 409: use Healing Actions, the
rollback preview on the GitOps page, or `deploy`.

## Generated Files

Source: [`generated_files.py`](../backend/app/api/routes/generated_files.py)

| Method | Path | Direct access |
| --- | --- | --- |
| GET | `/api/projects/{project_id}/generate/options` | Authenticated |
| POST | `/api/projects/{project_id}/generate` | Authenticated |
| GET | `/api/projects/{project_id}/generated-files` | Authenticated |
| GET | `/api/projects/{project_id}/result` | Authenticated |
| GET | `/api/generated-files/{file_id}` | Authenticated |
| GET | `/api/generated-files/{file_id}/download` | Authenticated |
| GET | `/api/projects/{project_id}/download/zip` | Authenticated |
| GET | `/api/projects/{project_id}/download/pdf` | Authenticated |

## Github

Source: [`github.py`](../backend/app/api/routes/github.py)

| Method | Path | Direct access |
| --- | --- | --- |
| POST | `/api/projects/{project_id}/github/create-repo` | Authenticated |
| GET | `/api/projects/{project_id}/github/push-target` | Authenticated |
| GET | `/api/projects/{project_id}/github/branches` | Authenticated |
| POST | `/api/projects/{project_id}/github/push-generated-files` | Authenticated |
| POST | `/api/projects/{project_id}/github/create-gitops-repo` | Authenticated |
| GET | `/api/projects/{project_id}/images` | Authenticated |

## Gitops

Source: [`gitops.py`](../backend/app/api/routes/gitops.py)

| Method | Path | Direct access |
| --- | --- | --- |
| GET | `/api/gitops/applications` | Authenticated |
| POST | `/api/projects/{project_id}/gitops/application` | Authenticated |
| GET | `/api/projects/{project_id}/gitops/status` | Authenticated |
| POST | `/api/projects/{project_id}/gitops/sync` | Authenticated |
| POST | `/api/projects/{project_id}/gitops/refresh` | Authenticated |
| GET | `/api/projects/{project_id}/gitops/history` | Authenticated |
| GET | `/api/projects/{project_id}/gitops/operations` | Authenticated |
| POST | `/api/projects/{project_id}/gitops/retry` | Authenticated |
| GET | `/api/projects/{project_id}/gitops/rollback-preview` | Authenticated |
| POST | `/api/projects/{project_id}/gitops/rollback` | Authenticated |

`rollback` opens a pull request and is off until `GITOPS_ROLLBACK_ENABLED=true`. See
[project operations](project-operations-roadmap.md).

## Guest

Source: [`guest.py`](../backend/app/api/routes/guest.py)

| Method | Path | Direct access |
| --- | --- | --- |
| GET | `/api/guest/usage` | No bearer dependency (see route) |
| POST | `/api/guest/usage/increment` | No bearer dependency (see route) |
| POST | `/api/guest/generate` | No bearer dependency (see route) |

## Healing

Source: [`healing.py`](../backend/app/api/routes/healing.py)

| Method | Path | Direct access |
| --- | --- | --- |
| POST | `/api/healing/analyze` | Authenticated |
| GET | `/api/healing/actions` | Authenticated |
| POST | `/api/healing/actions` | Authenticated |
| POST | `/api/healing/actions/{action_id}/approve` | Admin |
| POST | `/api/healing/actions/{action_id}/decline` | Admin |
| POST | `/api/healing/actions/{action_id}/cancel` | Authenticated |
| POST | `/api/healing/actions/{action_id}/execute` | Authenticated |

Creating an action only records it. Production restarts, scaling and rollbacks need
approval before `execute`. `decline` and `cancel` close a request that has not run
yet. See [Healing actions](healing-actions.md) for the statuses and rules.

## Incidents

Source: [`incidents.py`](../backend/app/api/routes/incidents.py)

| Method | Path | Direct access |
| --- | --- | --- |
| GET | `/api/incidents` | Authenticated |
| POST | `/api/incidents` | Authenticated |
| GET | `/api/incidents/{incident_id}` | Authenticated |
| PATCH | `/api/incidents/{incident_id}` | Authenticated |
| POST | `/api/incidents/{incident_id}/resolve` | Authenticated |
| POST | `/api/incidents/{incident_id}/rollback` | Authenticated |
| POST | `/api/incidents/{incident_id}/restart` | Authenticated |
| POST | `/api/incidents/{incident_id}/analyze` | Authenticated |
| GET | `/api/incidents/{incident_id}/ai-analysis` | Authenticated |

`restart` and `rollback` create a healing action for the incident and return it.

## Infrastructure

Source: [`infrastructure.py`](../backend/app/api/routes/infrastructure.py)

| Method | Path | Direct access |
| --- | --- | --- |
| POST | `/api/infrastructure/generate` | Authenticated |
| GET | `/api/infrastructure/templates` | Authenticated |
| GET | `/api/infrastructure/templates/{template_id}` | Authenticated |

Source: [`infrastructure_workspace.py`](../backend/app/api/routes/infrastructure_workspace.py),
described in [Infrastructure workspace](infrastructure-workspace.md)

| Method | Path | Direct access |
| --- | --- | --- |
| GET | `/api/infrastructure/aws-connection` | Authenticated |
| PUT | `/api/infrastructure/aws-connection` | Authenticated |
| DELETE | `/api/infrastructure/aws-connection` | Authenticated |
| GET | `/api/infrastructure/aws-inventory` | Authenticated |
| POST | `/api/infrastructure/aws-estimate` | Authenticated |
| GET | `/api/infrastructure/plan-summary` | Authenticated |
| PUT | `/api/infrastructure/plan-summary` | Authenticated |
| DELETE | `/api/infrastructure/plan-summary` | Authenticated |

## Integrations

Source: [`integrations.py`](../backend/app/api/routes/integrations.py)

| Method | Path | Direct access |
| --- | --- | --- |
| GET | `/api/integrations` | Authenticated |
| POST | `/api/integrations/github/connect` | Admin |
| GET | `/api/integrations/github/status` | Authenticated |
| POST | `/api/integrations/github/user/connect` | Authenticated |
| POST | `/api/integrations/github/oauth/start` | Authenticated |
| DELETE | `/api/integrations/github/user` | Authenticated |
| GET | `/api/integrations/github/oauth/callback` | No bearer dependency (see route) |
| POST | `/api/integrations/ghcr/connect` | Admin |
| GET | `/api/integrations/ghcr/status` | Authenticated |
| POST | `/api/integrations/argocd/connect` | Admin |
| GET | `/api/integrations/argocd/status` | Authenticated |
| POST | `/api/integrations/kubernetes/connect` | Admin |
| GET | `/api/integrations/kubernetes/status` | Authenticated |

## Kubernetes

Source: [`kubernetes.py`](../backend/app/api/routes/kubernetes.py)

| Method | Path | Direct access |
| --- | --- | --- |
| GET | `/api/kubernetes/namespaces` | Authenticated |
| GET | `/api/kubernetes/pods` | Authenticated |
| GET | `/api/kubernetes/deployments` | Authenticated |
| GET | `/api/kubernetes/services` | Authenticated |
| GET | `/api/kubernetes/ingress` | Authenticated |
| GET | `/api/kubernetes/configmaps` | Authenticated |
| GET | `/api/kubernetes/hpa` | Authenticated |
| POST | `/api/kubernetes/incidents/analyze` | Authenticated |
| POST | `/api/kubernetes/incidents/{pod_name}/ai-fix` | Authenticated |
| GET | `/api/kubernetes/pods/{pod_name}/logs` | Authenticated |
| GET | `/api/kubernetes/pods/{pod_name}/events` | Authenticated |

## Logs

Source: [`logs.py`](../backend/app/api/routes/logs.py)

| Method | Path | Direct access |
| --- | --- | --- |
| GET | `/api/logs` | Authenticated |
| GET | `/api/logs/services` | Authenticated |
| GET | `/api/logs/search` | Authenticated |
| GET | `/api/logs/projects/{project_id}/targets` | Authenticated |
| GET | `/api/logs/projects/{project_id}/pod` | Authenticated |

The last two read one pod of a project. See [project pod logs](project-pod-logs.md).

## Monitoring

Source: [`monitoring.py`](../backend/app/api/routes/monitoring.py)

| Method | Path | Direct access |
| --- | --- | --- |
| GET | `/api/monitoring/overview` | Authenticated |
| GET | `/api/monitoring/cpu` | Authenticated |
| GET | `/api/monitoring/memory` | Authenticated |
| GET | `/api/monitoring/request-rate` | Authenticated |
| GET | `/api/monitoring/error-rate` | Authenticated |
| GET | `/api/monitoring/latency` | Authenticated |
| GET | `/api/monitoring/alerts` | Authenticated |
| GET | `/api/monitoring/projects/{project_id}` | Authenticated |
| GET | `/api/monitoring/projects/{project_id}/workloads` | Authenticated |
| GET | `/api/monitoring/projects/{project_id}/incidents` | Authenticated |
| POST | `/api/monitoring/projects/{project_id}/alerts/{alert_id}/incident` | Authenticated |
| GET | `/api/monitoring/projects/{project_id}/external-alerts` | Authenticated |
| POST | `/api/monitoring/projects/{project_id}/external-alerts/{alert_id}/incident` | Authenticated |

Source: [`project_evidence.py`](../backend/app/api/routes/project_evidence.py),
described in [Investigation evidence](project-investigation-evidence.md)

| Method | Path | Direct access |
| --- | --- | --- |
| GET | `/api/monitoring/projects/{project_id}/evidence` | Authenticated |

Source: [`project_telemetry.py`](../backend/app/api/routes/project_telemetry.py) and
[`project_telemetry_history.py`](../backend/app/api/routes/project_telemetry_history.py),
described in [External project monitoring](external-project-monitoring.md)

| Method | Path | Direct access |
| --- | --- | --- |
| GET | `/api/monitoring/projects/{project_id}/external-connection` | Authenticated |
| POST | `/api/monitoring/projects/{project_id}/external-connection` | Authenticated |
| DELETE | `/api/monitoring/projects/{project_id}/external-connection` | Authenticated |
| GET | `/api/monitoring/projects/{project_id}/external-logs` | Authenticated |
| POST | `/api/monitoring/projects/{project_id}/external-logs` | Authenticated |
| DELETE | `/api/monitoring/projects/{project_id}/external-logs` | Authenticated |
| GET | `/api/monitoring/projects/{project_id}/external-history` | Authenticated |
| POST | `/api/monitoring/projects/{project_id}/external-history` | Authenticated |
| DELETE | `/api/monitoring/projects/{project_id}/external-history` | Authenticated |
| GET | `/api/monitoring/reporter/{namespace}.yaml` | No bearer dependency (see route) |
| POST | `/api/monitoring/external/{project_id}/snapshots` | Own token, no bearer (see route) |
| POST | `/api/monitoring/external/{project_id}/logs` | Own token, no bearer (see route) |

## OpsMind

Source: [`chatbot.py`](../backend/app/api/routes/chatbot.py)

| Method | Path | Direct access |
| --- | --- | --- |
| GET | `/api/opsmind/capabilities` | Authenticated |
| POST | `/api/opsmind/conversations` | Authenticated |
| GET | `/api/opsmind/conversations` | Authenticated |
| GET | `/api/opsmind/conversations/{conversation_id}` | Authenticated |
| DELETE | `/api/opsmind/conversations/{conversation_id}` | Authenticated |
| GET | `/api/opsmind/conversations/{conversation_id}/messages` | Authenticated |
| POST | `/api/opsmind/conversations/{conversation_id}/messages` | Authenticated |
| GET | `/api/opsmind/conversations/{conversation_id}/turns/{turn_id}` | Authenticated |

The same routes also answer under the older `/api/chatbot` prefix. See the
[OpsMind architecture](chatbot-architecture.md).

## Project Analysis

Source: [`project_analysis.py`](../backend/app/api/routes/project_analysis.py)

| Method | Path | Direct access |
| --- | --- | --- |
| POST | `/api/projects/upload` | Authenticated |
| GET | `/api/projects/{project_id}/upload-status` | Authenticated |
| POST | `/api/projects/import-from-github` | Authenticated |
| POST | `/api/projects/{project_id}/analyze-github-repo` | Authenticated |
| POST | `/api/projects/{project_id}/analyze` | Authenticated |
| GET | `/api/projects/{project_id}/analysis` | Authenticated |
| PUT | `/api/projects/{project_id}/analysis/profile` | Authenticated |
| GET | `/api/projects/{project_id}/analysis/files` | Authenticated |
| GET | `/api/projects/{project_id}/analysis/generate/options` | Authenticated |
| POST | `/api/projects/{project_id}/generate-from-analysis` | Authenticated |
| POST | `/api/projects/{project_id}/regenerate-file` | Authenticated |

## Projects

Source: [`projects.py`](../backend/app/api/routes/projects.py)

| Method | Path | Direct access |
| --- | --- | --- |
| POST | `/api/projects` | Authenticated |
| GET | `/api/projects` | Authenticated |
| GET | `/api/projects/{project_id}` | Authenticated |
| PATCH | `/api/projects/{project_id}` | Authenticated |
| DELETE | `/api/projects/{project_id}` | Authenticated |

## Security

Source: [`security.py`](../backend/app/api/routes/security.py)

| Method | Path | Direct access |
| --- | --- | --- |
| GET | `/api/security/scanner` | Authenticated |
| POST | `/api/security/scan/project/{project_id}` | Authenticated |
| GET | `/api/security/scans` | Authenticated |
| GET | `/api/security/scans/{scan_id}` | Authenticated |

`scan_type` selects what is scanned, and the optional form file `archive` replaces the
linked repository. The list leaves out the findings; read one scan to get them. See
[Security scans](security-scans.md).

## Users

Source: [`users.py`](../backend/app/api/routes/users.py)

| Method | Path | Direct access |
| --- | --- | --- |
| GET | `/api/users/me` | Authenticated |
| POST | `/api/users/me/password` | Authenticated |
| POST | `/api/users/me/delete` | Authenticated |
| GET | `/api/users/dashboard` | Authenticated |

## Workspace settings

Source: [`workspace_settings.py`](../backend/app/api/routes/workspace_settings.py)

| Method | Path | Direct access |
| --- | --- | --- |
| GET | `/api/users/me/settings` | Authenticated |
| PUT | `/api/users/me/settings` | Authenticated |

---

Update this inventory when routes change. OAuth callback and token/guest endpoints use their own validation, not bearer authentication.
