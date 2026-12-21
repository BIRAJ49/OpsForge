# Dedicated EC2 staging deployment

OpsForge staging uses a dedicated EC2 instance with Docker Compose, its own database, Redis and credentials, and the same published application image digests as production.

- The normal branch flow is **feature → dev → staging → main**. The `Build and stage release` workflow runs on protected `staging`, builds, scans and attests the release once, deploys the exact digests, checks public readiness and uploads an immutable release manifest. Open a staging → main PR only after this workflow succeeds and manual testing is complete. Production verifies the staging commit tree, manifest, workflow success and both image attestations; it deploys those digests without rebuilding.
- The GitHub `staging` environment permits deployments from `staging` only. Configure `EC2_STAGING_INSTANCE_ID`, `EC2_STAGING_AWS_REGION`, `EC2_STAGING_ROLE_ARN`, and `OPSFORGE_STAGING_URL` there. Set the repository variable `ENABLE_EC2_STAGING_DEPLOYMENT=true`. The role trusts only this repository's staging environment and can invoke only `OpsForge-DeployEc2Staging` on the staging instance.
- Install [run-command.yml](run-command.yml) as the SSM command document `OpsForge-DeployEc2Staging`. The instance must be online in SSM. The existing root-owned Compose project at `/opt/opsforge-staging/compose.yml` uses `BACKEND_IMAGE` and `FRONTEND_IMAGE` from its root-only `.env`, a persistent PostgreSQL volume, and a staging-specific public URL. It must not contain production secrets or volumes.
- The command preserves the database and existing environment values, updates the two image references, runs migrations, waits for health, and records `deployed-release`. New releases use verified SHA-256 digests, never floating tags.
- To redeploy the already-tested current staging commit, use **Redeploy verified release to EC2 staging** from `staging` with its full SHA. The workflow verifies provenance before contacting AWS. Check migration compatibility before rolling back.
- If Compose configuration or the SSM document changes, review and apply the corresponding changes to the staging host/document separately. Keep the instance and its database isolated from production.

## Promotion checklist

1. Merge reviewed feature PRs into `dev`.
2. Open and merge a `dev` → `staging` PR after the required CI and security gate passes.
3. Wait for the **Build and stage release** workflow to deploy and publish its release manifest. Manually verify staging.
4. Open `staging` → `main`, wait for its required CI gate (including the tested-tree check), and merge with a **merge commit**. Do not squash or rebase.
5. The production workflow resolves the second parent of the main merge, checks that the entire tree matches it, verifies the exact successful staging release manifest and attestations, then deploys the same image digests.

Existing strict branch protection remains enabled. After a promotion, sync the release merge history back into dev on a separate branch (merge `origin/main`, and `origin/staging` if necessary, into a branch based on `origin/dev`; use a reviewed PR to dev). This keeps later protected promotion PRs up to date without direct pushes to protected branches. If the manifest expires or a staging run fails, rerun staging and verify it before promoting.
