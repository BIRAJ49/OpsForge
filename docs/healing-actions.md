# Healing actions

A healing action is a recorded request to change a project's workload or an
incident. Nothing runs when the request is made. Somebody has to execute it, and
production changes also need an administrator's approval.

Project owners work on **Healing Actions** in the workspace. Administrators use
**Healing Actions** in the admin console, where they can approve, decline and
execute, but not request.

## What each action does

| Action | Effect when executed | Needs approval in production |
| --- | --- | --- |
| Restart | Kubernetes replaces the pods of one Deployment. The version stays the same. | Yes |
| Scale | Opens a pull request that changes the replica count. | Yes |
| Roll back | Opens a pull request that restores the deployment files of an earlier synced version. | Yes |
| Collect logs | Checks that the pod's logs can be read. No log lines are stored. | No |
| Create incident | Creates an incident in the project. | No |
| Mark resolved | Resolves the linked incident. It does not check the workload. | No |

The page offers restart, scale and roll back. The other three are available
through the API; the Logs and Incidents pages cover the same needs.

## Where requests come from

- **Healing Actions:** choose one of the deployments or versions that Argo CD
  reports for the project.
- **Incidents:** *Restart* finds the deployment named by the incident's service or
  pod. *Rollback* selects the newest earlier version. Both only create a request.
  If the incident does not name a deployment, choose it on Healing Actions.
- **Kubernetes:** *Request Restart* belongs to the project that owns the pod's
  namespace. The request targets the pod's Deployment, because the pod may be
  replaced before the request is executed.

## Rules

- Incomplete requests are refused when they are made, not after an approval.
- Scale and rollback requests are pinned to the Git revision that was reviewed. If
  the branch has moved on, the action is rejected and a new request is needed.
- A request runs at most once. Two people cannot execute it twice.
- Until a request is executed, an administrator can decline it and the project owner
  can cancel it. That is final: the same change needs a new request.
- Scale and rollback use the GitHub connection of the person who executes them.
  Without one, the request stays open.
- Self-reported external incidents cannot start a healing action.

## Results

| Status | Meaning | Next step |
| --- | --- | --- |
| `requested` | Recorded | Approve it if it changes production, then execute it |
| `approved` | An administrator agreed | Execute it |
| `executing` | Running | If this does not change, check the target before requesting it again |
| `restart_requested` | Kubernetes accepted the restart | Check the new pods on Monitoring |
| `pull_request_created` | Waiting for review | Merge it in GitHub and follow the rollout on Deployments |
| `executed` | Done | None |
| `declined` | An administrator refused it; nothing was changed | None |
| `cancelled` | Its project owner withdrew it; nothing was changed | None |
| `rejected` | A requirement was not met | Fix it and create a new request |
| `not_confirmed` | The outcome is unknown | Check the target before requesting it again |

A pull request or an accepted restart does not prove that the workload recovered.

## Requirements

Restart, scale and rollback need a project that is registered on the GitOps page
with its own namespace. Restarts also need a backend that can reach the cluster and
may patch Deployments ([`rbac.yaml`](../deploy/k8s/opsforge/rbac.yaml)). Rollback
is off until the operator sets `GITOPS_ROLLBACK_ENABLED=true`. See
[project operations](project-operations-roadmap.md) for the operator gates.
