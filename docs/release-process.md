# Source CI, staging verification and production promotion

**Not the flow in use.** Staging is stopped and `ENABLE_PRODUCTION_ONLY_GITOPS=true`
selects [Production-only GitOps](production-only-gitops.md): `dev` goes straight to
`main`, and the staging steps below are skipped.

This is the release contract implemented in the application repository. It is
different from a generated CI workflow in a user's repository. User upload,
analysis, file generation and download do not invoke any of these workflows.

## Workflows and exact branch policy

| Workflow | Trigger | Function |
| --- | --- | --- |
| [Pull request CI](../.github/workflows/pr-check.yml) | PR into `dev`, `staging` or `main` | Branch promotion policy, backend/frontend quality, source/configuration/dependency and image security, SonarQube; one fail-closed **CI and security gate**. |
| [Build and stage release](../.github/workflows/build.yml) | Push to `staging` or manual dispatch from `staging` | Revalidate exact commit and its merged dev→staging PR evidence, build/scan once, publish exact archives and attestations, open/update reviewed staging promotion PR, verify reconciliation and upload release manifest when enabled. |
| [Verify current GitOps staging release](../.github/workflows/deploy-ec2-test.yml) | Manual dispatch from `staging` with its current full SHA | Resolve an existing successful staging release, verify attestations, perform read-only SSM checks. This is not the retired EC2 test deployment. |
| [Promote verified staging release to production](../.github/workflows/promote-production.yml) | Push to `main` or manual dispatch from `main` | Resolve second parent of a two-parent merge, require equal source tree and exact staging manifest, verify both image attestations; deploy identical digests using production SSM if enabled. Never rebuild. |

**Both dev→staging and staging→main must be merge commits, not squash/rebase.**
Staging validation checks the existing merged PR, its SonarQube and aggregate
gate, and equality of the staging merge tree to its dev parent. Main PR policy
requires that its synthetic merge tree matches the staging head and that the
newest staging run for that exact SHA succeeded. Main promotion resolves its
second parent and repeats provenance checks.

Build/scan/publish uses immutable artifact IDs and checksums, exact scanned
archives, CycloneDX SBOMs, GHCR SHA tags/digests and attestations. Tags help locate
a release; the deployable identity is the approved digest pair.

## Normal operator sequence

1. Make a feature or fix branch from current `dev`, open a PR to `dev` and
   resolve the required gate/review. Do not push directly to protected branches.
2. Open the **dev → staging** PR (same repository), wait for gate and review,
   then merge with a merge commit. Staging must be powered on and configured for
   read-only verification; staging release cannot succeed against a stopped host.
3. Open the staging **Build and stage release** run. After publish, it opens the
   GitOps repo's `promote/opsforge-staging` PR and merges it once **GitOps
   policy gate** passes. That gate lets the promotion App change only image
   digests, so the GitOps PR needs no manual merge.
   Argo CD is the staging desired-state authority. Do not apply workload
   manifests from CI, SSH or ad hoc kubectl.
4. Wait for the staging run to complete. The authenticated SSM verifier checks
   `opsforge-staging` Argo Application synced/healthy, actual Deployment and pod
   image digests, origin API/database readiness. The public probe independently
   checks the configured HTTPS host.
5. Review the public site, login/project flow, API readiness and relevant test
   results. A manifest with `public_probe=cloudflare_challenge` means origin and
   digest checks succeeded but external readiness was **not** proved. Independently
   verify public readiness from a normal browser and record it before promotion.
6. Confirm the immutable artifact `staging-release-<full-sha>-<run-attempt>`
   includes `release.json`; see below. Only now open the **staging → main** PR.
7. Merge only after required gate and reviewed approvals, using a merge commit.
   The main workflow checks the tree, manifest and provenance. If the
   production feature flag is enabled, its protected environment uses
   AWS OIDC/SSM to deploy those same digests to the production Compose host.
   Verify the public readiness, backup record and digest pair before declaring success.
8. After production, reconcile protected branch history with a reviewed sync
   PR to `dev` (merge `origin/main` and, if necessary, `origin/staging` into a
   branch based on latest dev). Keep strict up-to-date protection. Do not force
   push or bypass policy when a promotion PR becomes out of date.

## What the staging manifest proves

`release.json` contains `release_sha`, `source_tree`, `backend_digest`,
`frontend_digest`, `run_id`, `run_attempt`, `origin_verified=true` and
`public_probe=ready|cloudflare_challenge`. Workflow artifact retention is
90 days (subject to repository storage policy and actual expiry). The resolver
[staging-release.sh](../.github/scripts/staging-release.sh) accepts only the newest
successful run for the exact staging SHA, successful deployment and manifest
upload step, a nonexpired matching artifact, and valid SHA/digest/tree fields.
It does **not** fall back to an old success if the newest run is pending or failed.
Origin-only verification cannot supply human public-route acceptance.

## Failure diagnosis

| Symptom | What to check | Correct recovery |
| --- | --- | --- |
| Branch promotion policy fails | Head repo/branch, dev→staging or staging→main direction, tested tree | Open the correct PR; sync history by reviewed PR if necessary. No bypass. |
| “No successful staging deployment and unexpired release manifest” | Exact staging head SHA, newest run status, enabled promotion, GitOps PR merged by the promote job, SSM verifier, artifact upload/retention | Repair actual failing stage; run **Build and stage release** from current staging on the eligible merge commit (it merges any new GitOps PR itself), and wait for fresh success/manifest. Rerun main PR checks afterward. The manual **Verify current GitOps staging release** workflow only rechecks an already successful release and cannot create the missing manifest. |
| Staging verifier waits/fails | EC2 instance running/SSM Online, correct account/region/instance, pinned verifier document, Argo health, migrations, actual pod imageID | Look up printed SSM command ID in Systems Manager. Inspect the intended staging cluster only, correct reviewed Git desired state or host prerequisite, then rerun staging. |
| HTTP 403 from Cloudflare | Exact known host and `cf-mitigated: challenge` condition | A genuine configured challenge is recorded separately; verify readiness manually. Any other HTTP, TLS or malformed readiness error fails. Never turn a failing readiness check into success. |
| SonarQube missing/failed | Project key, scoped token, HTTPS CA/trust, PR scan result | Repair credentials or quality issues; no fork secret exposure or skip. |
| Production SSM failure | Exact promoted pair, backup script, migrations, container health, public tunnel/probe | Follow [production runbook](production-runbook.md). Keep last successful receipt; do not rebuild/retag or blindly roll back incompatible database changes. |

See [rulesets and environment configuration](github-rulesets.md),
[staging README](../deploy/ec2-staging/README.md) and
[production README](../deploy/ec2-production/README.md). Configuration flags,
cloud resources and host power state are external operational facts; verify
them in the correct accounts. No source merge alone proves the hardened future
GitOps production root has been activated.
