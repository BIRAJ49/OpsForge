# Retired EC2 test deployment (historical)

The original standalone test instance is retired. This directory's
[run-command.yml](run-command.yml) and the repository's
[`compose.ec2-test.yml`](../../compose.ec2-test.yml) remain as compatibility
references, **not the active staging pipeline**. Do not recreate that instance
or register the historical SSM document just to satisfy current CI.

The filename [deploy-ec2-test.yml](../../.github/workflows/deploy-ec2-test.yml)
is retained for workflow history, but its workflow is now
**Verify current GitOps staging release**. It runs manually from `staging` with
the exact current successful staging SHA; it verifies attestations and read-only
K3s/Argo reconciliation via the staging SSM role. It does not deploy a test
Compose host or publish images from `main`.

Use the [dedicated EC2 staging guide](../ec2-staging/README.md) and
[current release procedure](../../docs/release-process.md) instead.

If a separately approved temporary test host is ever needed, use independent
credentials and isolated data, verify the planned cost and exact AWS region
before provisioning, validate the current compatibility manifests, and define
a new supported release procedure. Do not reactivate old credentials or
assume the retired workflow/environment exists.
