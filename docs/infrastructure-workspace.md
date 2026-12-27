# Infrastructure workspace

Every user owns an independent AWS role reference and imported Terraform summary.
No static AWS credentials or raw Terraform plan contents are stored.

## AWS activation (operator-controlled)

1. The platform operator supplies an approved AWS workload identity using the
   AWS SDK credential chain. Limit the principal's STS assumption permission
   to explicitly approved target roles. Never distribute its credentials to users.
2. In the Infrastructure page, copy the workspace's external ID. In the target
   AWS account, an authorized administrator must configure a role named
   `OpsForgeReadOnly` (or `OpsForgeReadOnly-<suffix>`). Its trust policy must
   name only the approved OpsForge workload principal and require the exact
   `sts:ExternalId` displayed to that user. Grant only `ec2:DescribeInstances`,
   `ec2:DescribeVolumes`, `ec2:DescribeVpcs`, `ec2:DescribeSubnets`, and
   `pricing:GetProducts`. Do not grant write actions.
3. After review, set `INFRASTRUCTURE_AWS_ENABLED=true` on the backend. It defaults
   to false. Save the role ARN and region in the UI, then fetch inventory.
   Saving is not proof that the trust works. Each query uses a fresh 15-minute
   restricted STS session and checks the account identity. Removing a saved
   reference does not revoke AWS trust; revoke that separately if necessary.
   Rotating the backend JWT secret changes generated external IDs, so update
   the reviewed role trust before restoring access.

Inventory covers EC2, EBS, VPCs and subnets in one supported region and reports
at most 100 resources of each kind; truncated or denied groups are labeled.
Prices use AWS public Linux shared on-demand EC2 and gp3 storage rates, quoted
in USD, not account billing or a complete plan estimate. Input instance count,
hours and full-month storage; other charges and discounts are excluded.
Unavailable or ambiguous prices fail closed. No provisioning or apply endpoint.

## Terraform review

In a trusted Terraform workspace, export an existing reviewed binary plan:

```sh
terraform show -json reviewed.tfplan > plan.json
```

Open the JSON in Infrastructure. Keep this file private; plans can contain
sensitive values. The browser extracts only format/version and aggregated
resource type/action/count, limited to 5 MiB and 1000 resource changes.
The app stores this user-reported summary, not the plan, addresses, or values.
No Terraform binary runs in OpsForge; importing does not grant apply permission.
Starter template previews remain independent of observed resources.

Production configuration and IAM trust are deliberately not changed by this
feature branch. An approved operator must enable the AWS connection.
