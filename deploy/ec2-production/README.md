# OpsForge production on one EC2 instance

**The earlier setup.** Production has run on K3s since 2026-12-25, see [Production-only GitOps](../../docs/production-only-gitops.md). Only the last section, about the backup upload, is in use. For a problem in production, open the [emergency guide](../../docs/production-runbook.md).

The protected **staging** workflow builds, scans and attests the images, then verifies their GitOps deployment on the isolated staging cluster. Production on **main** verifies the exact tested tree, release manifest and attestations; it never rebuilds. When explicitly enabled, the separate production Compose workflow uses SSM to send those immutable digests to the production EC2 host. It backs up PostgreSQL to S3 before migrations and verifies both origin readiness and public HTTPS readiness. See the [release process](../../docs/release-process.md). This describes the supported delivery configuration, not a claim that any host is currently running.

## EC2 and Cloudflare

- Attach an instance profile with Systems Manager access and permission to upload dumps to the production backup bucket. Use encrypted persistent EBS storage and an instance security group with no public inbound ports when using Cloudflare Tunnel.
- Install Docker Engine, Docker Compose 2.24.4 or newer, the AWS CLI, and cloudflared. Configure the tunnel to serve the public OpsForge hostname from `http://127.0.0.1:8080`. Enable Docker and cloudflared at boot.
- If Cloudflare Bot Fight Mode challenges the server's HTTPS health checks, assign a stable outbound IP and allowlist that one address with a zone-level Cloudflare IP Access Rule. Remove the exception before releasing or reassigning that address.
- Create root-owned `/opt/opsforge-production` with the root `docker-compose.yml` and this directory's `compose.yml` copied as `compose.ec2-production.yml`. Install `backup-postgres.sh` there and store the private, encrypted S3 bucket name and its region in `backup-bucket` and `aws-region`. Grant the instance role write access to its `postgres/` prefix. Install and verify a daily systemd backup schedule separately; the release command itself holds `deploy.lock` with `flock`. Coordinate scheduled backups with that lock to avoid overlapping a rollout.
- In the server directory, configure `.env` with a unique hex `POSTGRES_PASSWORD` and the HTTPS `OPSFORGE_PUBLIC_URL`. Configure `backend/.env` with `APP_ENV=production`, `JWT_SECRET_KEY`, `ADMIN_EMAIL`, and `ADMIN_PASSWORD`. Set both files to mode `0600`. Configure a real email provider for account verification and set the GitHub OAuth callback to the production hostname if those features are enabled.
- If the image registry packages are private, log the root Docker client in with pull-only permissions.

[Cloudflare Tunnel setup](https://developers.cloudflare.com/tunnel/get-started/) · [AWS instance permissions](https://docs.aws.amazon.com/systems-manager/latest/userguide/setup-instance-permissions.html)

## GitHub release configuration

1. Register [run-command.yml](run-command.yml) as a Systems Manager Command document named `OpsForge-DeployEc2Production` in the EC2 region. Use SSM Agent 3.3.2746.0 or newer for environment interpolation of command parameters.
2. Restrict the GitHub `production` environment to the protected `main` branch. Set `EC2_PRODUCTION_INSTANCE_ID`, `EC2_PRODUCTION_AWS_REGION`, `EC2_PRODUCTION_ROLE_ARN`, and `OPSFORGE_PRODUCTION_URL`.
3. Scope the AWS role's GitHub OIDC trust to this repository's `production` environment. Grant `ssm:SendCommand` on the exact production instance and deployment document, and `ssm:ListCommandInvocations` in the production region.
4. After configuring and verifying the origin and Cloudflare tunnel, set the repository variable `ENABLE_EC2_PRODUCTION_DEPLOYMENT` to `true`. Merge a successful staging release into main via a merge commit. The **Promote verified staging release to production** workflow checks the exact staging source tree, successful deployment manifest and signed digests, then deploys the identical images to production. A manual rerun from main promotes only that verified staging release; it never rebuilds.

[GitHub OIDC setup](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws) · [SSM document requirements](https://docs.aws.amazon.com/systems-manager/latest/userguide/documents.html)

## Recovery

Every rollout creates a nonempty custom-format PostgreSQL dump and uploads it to S3 before running migrations. Configure encryption via the approved bucket policy/default encryption. Successful upload is not a restore test; this script does not independently verify a remote checksum or restore the dump. Verify a restore from S3 before using this deployment for real user data and schedule backups between releases. For application rollback, deploy the previous known-good digest pair only if the database schema is compatible. Restore from the corresponding backup if the migration cannot be rolled back safely. The host atomically records the last verified digest pair in `/opt/opsforge-production/deployed-release`. A failed rollout is not an automatic database rollback. Follow the [production runbook](../../docs/production-runbook.md), and confirm the production instance, region, maintenance window and approval before starting or changing infrastructure.

## Production-only K3s backup export

After migrating production to the reviewed lean K3s overlay, keep the old Compose
volumes and backup script for recovery but replace the Compose backup service's
command with [upload-gitops-postgres-backups.sh](upload-gitops-postgres-backups.sh).
Run it as root under the existing deployment lock every 15 minutes, reusing the
existing private S3 bucket and region files. The Kubernetes CronJob creates a
custom-format archive every six hours; the uploader validates its namespace,
manifest, size, and SHA-256 before uploading. It accepts only a matching S3
checksum response and server-side encryption and then writes the uploaded
marker that permits local retention cleanup. The instance role needs S3 put
access to `postgres/production/` but no bucket listing, deletion, or read access.
It reports a service failure when no backup from the previous eight hours has
been uploaded. The single-object uploader is intended for dumps below S3's
single PUT limit (5 GB); larger deployments need the multipart backup uploader
and explicitly verified recovery permissions. Perform periodic independent
restore tests with an authorized recovery identity.

Validate the uploader locally with
`bash deploy/ec2-production/test-upload-gitops-postgres-backups.sh`.
