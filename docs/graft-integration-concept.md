# Graft patch rollouts in OpsForge

**Proposed integration only.** No implemented Graft adapter or Patch Rollouts view is asserted here.

OpsForge could show operators which services are running a reviewed fix and which still need attention. Graft owns the campaign workflow, from identifying affected repositories and preparing verified changes through maintainer review and tracking deployment evidence. OpsForge presents that status alongside its deployment inventory.

## First integration

Add a read-only **Patch Rollouts** view under **Deployments** if OpsForge is where operators check their deployments. If the same operators already use the CloudWard rollout view, link them to the existing view first.

Adapt the scoped read pattern described in `graft/docs/cloudward-integration.md` in the CloudWard repository. Map one OpsForge service to a registered Graft workload in the same repository and environment. Scope reads to the viewer's Graft workload and repository access. Show campaign and patch status, the last verification time, and a link to the review in Graft. Display unknown status when deployment evidence is missing or stale.

## Pilot

Use one real service and one approved fix. Follow the change from review through deployment and verify that OpsForge reports the workload as patched only after Graft has evidence of the fixed artifact serving that workload. Confirm that the view gives operators enough information to identify what still needs attention.

## Model training

Run the pilot with Graft's existing deterministic rules. Use the rollout to identify where maintainers spend time or where the rules miss a valid change. If learned ranking could help, collect independently reviewed cross-repository fixes and compare the trained ranker with the rules before relying on its recommendations.
