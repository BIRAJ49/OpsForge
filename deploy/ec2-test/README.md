# Deploy OpsForge to the EC2 test instance

> Historical setup only. The original test instance was retired. Use the [dedicated EC2 staging deployment](../ec2-staging/README.md) for current releases.

Pull requests use the required **CI and security gate**. It covers lint, frontend and backend tests, migration checks, build and image scans, dependency and secret scans, SonarQube, and the EC2 Compose and command configuration. **Build and stage release** publishes the verified images from `main`. **Deploy to EC2 test** takes a published commit SHA and runs manually from `dev`. It verifies both image attestations before contacting AWS.

## Prepare the test instance

1. On the Ubuntu instance, install Docker Engine and Compose 2.24.4 or newer. Enable the Docker service. The instance needs outbound HTTPS to Systems Manager and the container registries.
2. Put the repository's `docker-compose.yml` and `compose.ec2-test.yml` in `/opt/opsforge-test`. The directory, configuration files, and `/opt/opsforge-test/backend` should be owned by root and writable only by root. Run Command executes the Compose configuration as root.
3. Create `/opt/opsforge-test/.env` with `POSTGRES_PASSWORD`. Use a unique hex password so the database URL can include it. In `/opt/opsforge-test/backend/.env`, set `JWT_SECRET_KEY`, `ADMIN_EMAIL`, and `ADMIN_PASSWORD`. Use at least 16 characters for the JWT secret and admin password. Set both files to mode `0600`. If moving an existing manual test with the same Compose project, copy its existing environment files securely to preserve access to the database and admin account.
4. If the GHCR images are private, sign in to GHCR on EC2 with `sudo docker login ghcr.io` and a credential with `read:packages`. The root Docker client uses this credential to pull the images.
5. Attach an EC2 instance profile with `AmazonSSMManagedInstanceCore`. Check that SSM Agent 3.3.2746.0 or newer is running and that the instance is **Online** in Systems Manager Fleet Manager. [Instance profile setup](https://docs.aws.amazon.com/systems-manager/latest/userguide/setup-instance-permissions.html) · [SSM document requirements](https://docs.aws.amazon.com/systems-manager/latest/userguide/documents.html)

## Connect GitHub to AWS

1. In the instance's AWS region, register the repository's [Run Command document](run-command.yml) from your Mac. Run this command from the repository root with the AWS CLI signed in to the account that owns the test server.

   ```bash
   aws ssm create-document --region eu-north-1 \
     --name OpsForge-DeployEc2Test --document-type Command \
     --document-format YAML --content file://deploy/ec2-test/run-command.yml
   ```

   When updating the document, publish the new version and make it the default. Update the two Compose files on the instance when their configuration changes.

2. In the GitHub repo, open **Settings → Environments → New environment**. Name it `ec2-test` and allow deployments from `dev` only. Enable required reviewers if someone else will approve deployments.
3. In IAM, use the [GitHub OIDC provider](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws) with audience `sts.amazonaws.com`. Create a dedicated deploy role with `sts:AssumeRoleWithWebIdentity` trust limited to this repository and environment. In the trust policy, require an exact match for both condition keys.

   ```json
   {
     "StringEquals": {
       "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
       "token.actions.githubusercontent.com:sub": "repo:BIRAJ49/OpsForge:environment:ec2-test"
     }
   }
   ```

   If the repository uses immutable OIDC subjects, match the subject including its owner and repository IDs. Attach the permission policy below and replace the example account, region, and instance ID with the test instance's values. AWS scopes `SendCommand` to the exact document and instance. `ListCommandInvocations` uses a wildcard resource because it has no resource-level ARN. [AWS permissions reference](https://docs.aws.amazon.com/service-authorization/latest/reference/list_ssm.html)

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {
         "Effect": "Allow",
         "Action": "ssm:SendCommand",
         "Resource": [
           "arn:aws:ec2:eu-north-1:123456789012:instance/i-0123456789abcdef0",
           "arn:aws:ssm:eu-north-1:123456789012:document/OpsForge-DeployEc2Test"
         ]
       },
       {
         "Effect": "Allow",
         "Action": "ssm:ListCommandInvocations",
         "Resource": "*",
         "Condition": {
           "StringEquals": {"aws:RequestedRegion": "eu-north-1"}
         }
       }
     ]
   }
   ```

4. Add three **environment variables** to `ec2-test`.

   | Variable | Value |
   | --- | --- |
   | `EC2_TEST_AWS_REGION` | Region shown in EC2, for example `eu-north-1` |
   | `EC2_TEST_INSTANCE_ID` | Test instance ID from EC2 → Instances |
   | `EC2_TEST_ROLE_ARN` | ARN of the IAM role for GitHub Actions |

## Run a deployment

Start the test instance if it is stopped. In GitHub, open **Actions → Deploy to EC2 test → Run workflow**, select `dev`, and enter the full commit SHA from a successful `main` release. The deployment waits for migrations, container health, and the API readiness check. The run summary records both image digests. On a failure, look up the printed command ID in **Systems Manager → Run Command → Command history**.

To open the test app, forward port 8080 from your Mac over SSH and visit `http://localhost:8080`. To revert the app, select a previous published SHA after checking migration compatibility. A release can change the database schema, so take a database backup before deploying changes you may need to revert.
