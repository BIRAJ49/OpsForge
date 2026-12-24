# Production Cost Controls

Terraform creates an AWS monthly cost budget with a forecast alert at 80 percent and an actual-cost alert at 100 percent. The hardened Terraform root defaults to a USD 450 **monthly alert threshold** (`monthly_budget_usd`), not an EC2 price estimate, quota, or spending cap. The budget filters the `Project=OpsForge` cost allocation tag; untagged costs and resources outside its scope may not be included. Confirm tag activation, subscription scope and current usage in AWS Billing before any apply.

Cloudflare Access and GitHub usage may have separate plan limits. Stopping EC2 reduces compute charges but does not remove EBS, Elastic IP, S3, or other retained-resource charges. `terraform destroy` is not an operational stop procedure because it removes recoverable infrastructure.

Review AWS Cost Explorer monthly and document material changes. Separate the lean staging, Compose production, hardened future target, and independent AI dataset collector in cost reporting. Stopping either app instance does not stop a collector; a seven-day collection schedule is not an EC2 termination policy. Check current regional inventory and billing rather than assuming any host is running. The single-node design is a cost decision; EKS, RDS Multi-AZ, and managed observability are deferred until availability requirements justify them.

Do not reduce cost by removing the independent recovery path. The hardened K3s target
requires a retained encrypted data volume, six-hour K3s/PostgreSQL
backups in versioned encrypted S3, daily AWS Backup recovery points, and copies
in a second Region. Retention and restore-drill resources have ongoing cost and
belong in the budget. A larger EC2 instance is not a substitute for those
controls and does not change the platform's non-HA classification.
