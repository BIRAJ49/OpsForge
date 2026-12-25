# GitHub CI, security and repository protections

This guide specifies the intended repository settings; workflow source proves
behavior, not whether organization-level settings are actually enabled.
Review live settings with a repository owner. See [promotion procedure](release-process.md).

## Triggers and required checks

Pull requests into `dev`, `staging` and `main` run
[pr-check.yml](../.github/workflows/pr-check.yml). Protected `staging` pushes
and deliberate staging dispatch run [build.yml](../.github/workflows/build.yml);
protected `main` pushes and main dispatch run
[promote-production.yml](../.github/workflows/promote-production.yml).
[deploy-ec2-test.yml](../.github/workflows/deploy-ec2-test.yml) is now the
manual read-only **Verify current GitOps staging release** workflow. There
are no scheduled application CI/security/uptime workflows.

Require the stable source-repository aggregate check:

```text
CI and security gate
```

It fails closed on promotion policy, backend/frontend quality (including
migrations and tests), dependency/security/source/IaC and exact-image scans,
and SonarQube. Require the aggregate, not fragile implementation job names
as separate required checks. Staging additionally validates the merged
dev→staging PR's aggregate and SonarQube result and exact tested tree;
production validates the staging release receipt and provenance.

## Branch rulesets

Protect **dev, staging and main** in the source repo, with stricter reviewed
staging/production deployment environments. The PR workflow itself requires
same-repository `dev`→`staging` and `staging`→`main`. Configure active
rulesets for those exact refs:

- Pull request before merging; independent approving review, CODEOWNERS,
  dismiss stale reviews, approval of most recent push by another maintainer,
  and resolved conversations.
- Strict required `CI and security gate` from GitHub Actions; branches
  must be up to date.
- Block deletion, force pushes and non-fast-forward updates. No admin,
  deploy key or automation bypass.
- Allow merge commits. **Do not squash/rebase either promotion PR**: staging
  checks the dev second parent/merged PR, main checks the staging second
  parent/tree. Feature PRs may follow normal development merge policy.

Do not enable an additional ruleset update restriction that prevents reviewed
PR merges, or a redundant separate code-quality rule for the same gate.
Protect workflow/release/dependency/security configuration via
[CODEOWNERS](../.github/CODEOWNERS). A single-owner repo cannot independently
approve that owner's own PR: arrange a second trusted maintainer rather than
bypassing. Keep strict up-to-date protection; synchronize merged release
history to dev through a reviewed PR as described in [release process](release-process.md).

Protect the separate [OpsForge-GitOps](https://github.com/BIRAJ49/OpsForge-GitOps)
`main` with equivalent review/force-push controls and exactly
`GitOps policy gate` as its required GitOps check. The scoped GitHub App may
update its promotion branch, open PRs and merge its own PRs. It is a
pull-request-only bypass actor on the GitOps `main` ruleset and may skip the
code-owner review in branch protection, never the required check. That check
includes **Limit promotion App changes**, which fails any App PR that changes
more than the two image digests of one overlay; production may only take the
exact digests staging runs. The App has no Workflows permission, so it cannot
edit that check. GitOps validation is a distinct gate over Kubernetes desired
state.

## GitHub Actions permissions

Default `GITHUB_TOKEN` permissions read-only; Actions auto-create/approve PR
setting disabled (staging promotion uses its own scoped App). Require
full-commit-SHA-pinned actions and approve the specific actions used by source
and GitOps workflow files, including GitHub, Docker, Aqua Security, SonarSource,
and AWS OIDC credential actions. Inspect pinned workflow files on upgrade.

Only publish receives package-write and attestation permissions. It verifies
already-scanned artifacts and publishes without rebuilding. The staging
verification and production deployment jobs independently obtain short-lived
AWS credentials through their protected environments; they must not have
unrestricted cloud or cluster credentials. The staging SSM document is
read-only; production is scoped to the exact host and deployment document.
The normal application build, test and scan jobs do not hold these roles.

Keep GHCR packages private where required; allow the GitOps validator to read
the packages and provide target-runtime pull credentials via restricted
secret handling. Do not introduce a long-lived package-write PAT into the
build; same-repo publication uses `GITHUB_TOKEN`.

## Configuration

| Repository secret | Purpose |
| --- | --- |
| `SONAR_TOKEN` | Scoped SonarQube analysis token |
| `SONAR_ROOT_CERT` | Optional private CA for SonarQube TLS |
| `GITOPS_APP_CLIENT_ID` | Scoped GitHub App client ID |
| `GITOPS_APP_PRIVATE_KEY` | App private key |

| Repository variable | Purpose |
| --- | --- |
| `SONAR_HOST_URL` | HTTPS SonarQube server |
| `GITOPS_OWNER` | GitOps owner; defaults to the repository owner |
| `GITOPS_REPOSITORY` | Defaults to `OpsForge-GitOps` |
| `ENABLE_GITOPS_STAGING_PROMOTION` | Set exactly `true` only after dedicated staging prerequisites and verification are ready |
| `ENABLE_EC2_PRODUCTION_DEPLOYMENT` | Set exactly `true` only after reviewed production readiness, backups and protected environment |

| GitHub environment | Allowed branch | Environment variables |
| --- | --- | --- |
| `staging` | `staging` | `EC2_STAGING_INSTANCE_ID`, `EC2_STAGING_AWS_REGION`, `EC2_STAGING_ROLE_ARN`, `OPSFORGE_STAGING_URL` |
| `production` | `main` | `EC2_PRODUCTION_INSTANCE_ID`, `EC2_PRODUCTION_AWS_REGION`, `EC2_PRODUCTION_ROLE_ARN`, `OPSFORGE_PRODUCTION_URL` |

Use independent reviewers for production and the exact environment OIDC subject
in each role's trust. See [staging](../deploy/ec2-staging/README.md) and
[production](../deploy/ec2-production/README.md). Confirm the target account,
region and IDs with the operator; do not expose credentials in docs, PRs or
logs. Clean legacy variables/tokens only after checking other operators do not
use them; the old `ENABLE_GITOPS_PROMOTION` switch is not read.

The GitHub App installation must be limited to the GitOps repository,
Contents read/write and Pull requests read/write. No admin, Actions, Workflows,
environment, secret or package-write permission. Sonar project key must match
[`sonar-project.properties`](../sonar-project.properties). SonarQube scans PRs
under the current plan; staging validates the original merge PR gate instead of
requiring a separate branch scan. Missing secrets fail closed. Do not expose
secrets to untrusted forks through `pull_request_target`; a maintainer should
review and bring the changes to a trusted branch.

## Security event policy and quality baseline

The intended project policy avoids scheduled bot scans, dependency-update PRs
and duplicate check integrations when a single visible gate is desired.
Dependabot version/security PRs, default CodeQL or GitGuardian application
checks are separate repository settings; verify before changing or disabling
them. Retain secret scanning and push protection. No scheduled GitHub Actions
uptime or SARIF upload is implemented here. Independent monitoring is needed
for actual uptime and alerting; periodic security maintenance is an explicit
operator process.

Ruff lint covers the full backend and format enforcement covers changed Python
files in the PR/exact staging commit. Frontend uses locked npm dependencies with
lint, Vitest coverage and build. Dependency audits, actionlint, source/config
Trivy and exact-image scans are mandatory, with approved exemptions documented
in the tracked policy. Fix failures rather than shrinking the protection boundary.
