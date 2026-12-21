# Dedicated EC2 staging deployment

OpsForge staging uses its dedicated EC2 K3s cluster with Argo CD, an isolated PostgreSQL/Redis and credentials, and the same verified application image digests promoted to production.

- The normal branch flow is **feature → dev → staging → main**. The `Build and stage release` workflow runs on protected `staging`, builds, scans and attests the release once, opens a digest-only OpsForge-GitOps PR; after that PR is reviewed and merged, Argo CD reconciles Kubernetes. The workflow verifies real pod digests, Argo health and public readiness and uploads an immutable release manifest. Open a staging → main PR only after this workflow succeeds and manual testing is complete. Production verifies the staging commit tree, manifest, workflow success and both image attestations; it deploys those digests without rebuilding.
- The GitHub `staging` environment permits deployments from `staging` only. Configure `EC2_STAGING_INSTANCE_ID`, `EC2_STAGING_AWS_REGION`, `EC2_STAGING_ROLE_ARN`, and `OPSFORGE_STAGING_URL` there. Set `ENABLE_GITOPS_STAGING_PROMOTION=true` and disable the legacy Compose deployment. The role trusts only this repository's staging environment and can invoke only the read-only `OpsForge-VerifyGitOpsStaging` command on the staging instance.
- Install [verify-gitops.yml](verify-gitops.yml) as SSM document `OpsForge-VerifyGitOpsStaging`. It observes Argo CD and Kubernetes only; GitOps main is the sole application desired state writer. See the OpsForge-GitOps lean staging profile for bootstrap and migration.
- Argo CD reconciles Deployments, StatefulSets, migrations and ingress from Git. No CI job applies workload manifests or runs Docker Compose on staging.
- To recheck the already-tested current staging commit, use **Verify current GitOps staging release** from `staging` with its full SHA. Revert or promote desired state through a reviewed GitOps PR, not a direct deployment. The workflow verifies provenance before contacting AWS. Check migration compatibility before rolling back.
- If the host bootstrap or SSM verification document changes, review and apply the corresponding operator change separately. Keep the instance and its database isolated from production.

## Promotion checklist

1. Merge reviewed feature PRs into `dev`.
2. Open and merge a `dev` → `staging` PR after the required CI and security gate passes.
3. Review and merge the digest-only PR opened in OpsForge-GitOps. Wait for Argo CD reconciliation and for the **Build and stage release** workflow to publish its release manifest. Manually verify staging.
4. Open `staging` → `main`, wait for its required CI gate (including the tested-tree check), and merge with a **merge commit**. Do not squash or rebase.
5. The production workflow resolves the second parent of the main merge, checks that the entire tree matches it, verifies the exact successful staging release manifest and attestations, then deploys the same image digests.

Existing strict branch protection remains enabled. After a promotion, sync the release merge history back into dev on a separate branch (merge `origin/main`, and `origin/staging` if necessary, into a branch based on `origin/dev`; use a reviewed PR to dev). This keeps later protected promotion PRs up to date without direct pushes to protected branches. If the manifest expires or a staging run fails, rerun staging and verify it before promoting.
