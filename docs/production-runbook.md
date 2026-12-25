# OpsForge production operations and recovery

**Choose the actual runtime first.** The current source promotion targets EC2
Docker Compose, not a production Kubernetes root. This guide covers that
path, followed by the legacy/hardened K3s distinction. Do not operate staging,
the dataset collector or a different Kubernetes context by mistake.

## Before a production release

1. Confirm the approved account/region, expected production instance and host
   identity. If it is intentionally stopped, get operator approval before
   starting it. Confirm SSM is Online, Docker and cloudflared are healthy,
   correct config exists and an off-host backup/restore path has been tested.
2. Review exact staging release SHA, successful deployment/manifest,
   attestations, public staging checks and the production PR. Follow the
   [promotion procedure](release-process.md); feature flag, environment review
   and main merge commit are separate controls.
3. Confirm the database change is compatible with rollback, storage/capacity
   is sufficient, and backup bucket/permissions are ready. Do not run
   production migrations simply to test a new image.

The source workflow invokes
[`OpsForge-DeployEc2Production`](../deploy/ec2-production/run-command.yml) on the
configured host after the provenance gate. The document locks
`/opt/opsforge-production/deploy.lock`, pulls digest-pinned images, waits for
PostgreSQL/Redis, invokes [backup script](../deploy/ec2-production/backup-postgres.sh),
runs Compose (including the migration service), checks origin readiness and
public home/API/database readiness. Only on success does it atomically replace
`deployed-release`. The backup script produces a nonempty custom-format dump
and uploads it to S3; restore validation and retention are operator obligations.

## Read-only verification

Run only on the intentionally selected production instance via SSM. Do not
print `.env`, credentials, docker registry auth or complete Compose config.

```bash
cd /opt/opsforge-production
sudo systemctl is-active docker cloudflared
sudo cat deployed-release
curl -fsS http://127.0.0.1:8080/api/health/ready
```

The receipt should contain only release SHA and two immutable digest variables.
If it is missing, do not infer success. Inspect the exact SSM command ID in
Run Command history; check container running state and logs with the proper
Compose project/override and previously approved digest values. Ensure logs
are redacted before sharing.

From an operator browser verify the configured public HTTPS page and
`/api/health/ready` (data.status=ready, data.database=healthy), plus the
critical authenticated journeys. Origin readiness alone isn't external uptime.

## Failure / rollback

| Failure | Response |
| --- | --- |
| Missing successful staging manifest or attestation | Do not deploy. Repair/rerun staging per [release procedure](release-process.md). |
| SSM unavailable or wrong host | Verify account, region, instance state, role and document version. Do not switch to another EC2 instance simply to get a release green. |
| Backup fails | Stop promotion; inspect backup permissions, destination and capacity. Do not skip backup. |
| Migration or API readiness fails | Preserve logs/backup/last known-good receipt; assess migration state and whether a compatible forward fix or rollback is safe. |
| Public HTTPS fails after origin success | Inspect tunnel, DNS/edge policy and public readiness independently. Do not use an origin-only check as successful production release. |
| Image regression with compatible schema | Use a reviewed recovery operation with the previously verified digest pair, never a mutable tag or an image rebuild. Record decision and rerun readiness. |
| Incompatible schema or data corruption | Restore a validated dump into an isolated new database first, compare schema and data, then approve the recovery/switchover. Do not blindly rerun migrations against production or restore over a live database. |

For a manual diagnostic or emergency restart, record the incident and restore
the intended state. The normal production path is the reviewed digest promotion.
The [production host guide](../deploy/ec2-production/README.md) names required
configuration, identity and backup prerequisites.

## Backup and recovery evidence

Schedule off-host logical backups between releases, verify object retention
and encryption, and perform regular isolated restore drills. Check the
custom-format dump with `pg_restore --list`, verify checksum after downloading,
restore into an empty drill database using non-production credentials, and
validate schema, representative row counts and application read/write.
Record date, object key/version/hash, recovered commit/digests, recovery time
and failure evidence. The current S3 upload is not equivalent to tested DR.

Use retained EBS and snapshots according to the actual host configuration.
Stopping an EC2 instance preserves it and the attached volumes; termination
or deleting volumes is not the same as stopping. Do not destroy/replace a live
instance to solve availability or disk pressure.

## Legacy and hardened Kubernetes recovery (separate)

The compatibility Kubernetes manifests in `deploy/k8s/` and the previous
GitOps `production/` root remain separate from the canonical hardened target.
Do not apply both roots or install the production root onto the lean staging
host. For hardened K3s activation and backup/recovery use
[single-node K3s operations](single-node-k3s-operations.md) and the companion
[GitOps operations guide](https://github.com/BIRAJ49/OpsForge-GitOps/blob/main/docs/operations.md).
A non-cascading ownership handoff must preserve workloads and state; Git
reconstructs desired state, not database content or secret values.

If recovering a **confirmed legacy** Sealed Secrets installation, export the
controller key securely (never through CI or public logs), retain an encrypted
offline copy, and restore only to the approved isolated recovery cluster.
The hardened target uses separate external secret and K3s token recovery
contracts; do not mix those procedures. Verify restored data, exact GitOps
digests, Argo health, ingress, certificate/access restrictions, telemetry and
rollback before any DNS change. Never claim the future RPO/RTO as met until
actual drills are measured.
