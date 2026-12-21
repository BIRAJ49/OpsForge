# Dedicated EC2 staging deployment

OpsForge staging uses a dedicated EC2 instance with Docker Compose, its own database, Redis and credentials, and the same published application image digests as production.

- The `Build and stage release` workflow on protected `main` builds, scans and attests the release once, deploys those digests to staging, checks public readiness, and only then deploys production when EC2 staging deployment is enabled.
- The GitHub `staging` environment permits deployments from `main` only. Configure `EC2_STAGING_INSTANCE_ID`, `EC2_STAGING_AWS_REGION`, `EC2_STAGING_ROLE_ARN`, and `OPSFORGE_STAGING_URL` there. Set the repository variable `ENABLE_EC2_STAGING_DEPLOYMENT=true`. The role trusts only this repository's staging environment and can invoke only `OpsForge-DeployEc2Staging` on the staging instance.
- Install [run-command.yml](run-command.yml) as the SSM command document `OpsForge-DeployEc2Staging`. The instance must be online in SSM. The existing root-owned Compose project at `/opt/opsforge-staging/compose.yml` uses `BACKEND_IMAGE` and `FRONTEND_IMAGE` from its root-only `.env`, a persistent PostgreSQL volume, and a staging-specific public URL. It must not contain production secrets or volumes.
- The command preserves the database and existing environment values, updates the two image references, runs migrations, waits for health, and records `deployed-release`. New releases use verified SHA-256 digests, never floating tags.
- To redeploy an already-published main commit, use **Redeploy verified release to EC2 staging** from `main` with the full release SHA. The workflow verifies provenance before contacting AWS. Check migration compatibility before rolling back.
- If Compose configuration or the SSM document changes, review and apply the corresponding changes to the staging host/document separately. Keep the instance and its database isolated from production.
