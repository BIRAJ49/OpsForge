# OpsForge production: when something goes wrong

Production is one EC2 server with K3s, a small Kubernetes. Argo CD on the same
server keeps it equal to the `main` branch of
[OpsForge-GitOps](https://github.com/BIRAJ49/OpsForge-GitOps). Visitors come in
through a Cloudflare tunnel. There is no second server: when this one is down,
the whole site is down.

Three rules for every incident:

- **Change Git, not the server.** Argo CD undoes what you change by hand.
- **Never delete a volume or a backup** to make something work again.
- **Never start the earlier Docker Compose setup** in `/opt/opsforge-production`
  next to K3s. Two systems would write at the same time.

## What runs where

| Part | Namespace | Name |
| --- | --- | --- |
| Website and API | `opsforge-production` | Deployments `opsforge-frontend` and `opsforge-backend` |
| Database and cache | `opsforge-production` | StatefulSets `postgres` and `redis` |
| Database update of a release | `opsforge-production` | Job `opsforge-migrate` |
| Backup every six hours | `opsforge-production` | CronJob `postgres-backup`, volume `postgres-backups` |
| OpsMind model | `opsforge-production` | Deployment `opsforge-qwen` |
| Argo CD | `argocd` | Application `opsforge-production` |
| Passwords and keys | `opsforge-production` | Secrets `opsforge-runtime`, `opsforge-ghcr`, `opsforge-qwen-auth` |

The secrets are only on the server. They are in neither repository.

## Look first

Open `https://opsforge.birajadhikari49.com.np/api/health/ready`. A healthy site
answers with `"status": "ready"` and `"database": "healthy"`.

Then open a session on the server with AWS Systems Manager. These commands only
read:

```bash
sudo k3s kubectl -n argocd get application opsforge-production
sudo k3s kubectl -n opsforge-production get pods,jobs
sudo k3s kubectl -n opsforge-production get events --sort-by=.lastTimestamp | tail -20
sudo k3s kubectl -n opsforge-production logs deployment/opsforge-backend --tail=100
df -h / && free -m
```

Do not print secrets, and read logs before you share them.

## What to do

| What you see | Where to look | What to do |
| --- | --- | --- |
| The site does not open, but all pods are running | The Cloudflare tunnel: `systemctl status cloudflared` and the Cloudflare dashboard | Start the tunnel again. Nothing in OpsForge has to change. |
| `DATABASE_UNAVAILABLE` | Pod `postgres-0`, its log, free disk space | Solve the cause. The API recovers by itself. |
| A merged release is not live | The Argo CD application: is it `Synced` and `Healthy`? The Jobs: did one fail? | See the next two rows. Otherwise read the message of the application. |
| The Job `postgres-backup-before-update` failed | The log of the Job, free disk space | The database is unchanged and the earlier version is still running. Solve the cause, then sync again. Do not skip the backup. |
| The Job `opsforge-migrate` failed | The log of the Job | The earlier version is still running. Save the log, then fix it with a new release. |
| The new version has a serious bug | | [Go back to the earlier version](https://github.com/BIRAJ49/OpsForge-GitOps/blob/main/docs/operations.md#rollback-and-failed-migration). The database stays as it is. |
| The disk is full | `df -h /`, `sudo du -xh --max-depth=3 /var/lib \| sort -h \| tail` | Find out what grew before you remove anything. Backups without an `.uploaded` file exist only here. |
| The newest backup is older than eight hours | The latest Job of `postgres-backup`, and the upload service: `systemctl list-timers --all` | Solve the cause, then check that a new `.uploaded` file appears. |
| Data is wrong or gone | | [Restore the database](#restore-the-database) |
| The server is gone | | [Build the server again](#build-the-server-again) |

## Nobody can manage the site

A start of the server creates the administrator from `ADMIN_EMAIL` only when this
account does not exist. It does not change an account that exists, so a disabled
administrator stays disabled. When no other administrator is left, give the account its
rights back with this command. The password stays the same, and every login of the account
ends.

```bash
sudo k3s kubectl -n opsforge-production exec deployment/opsforge-backend -- \
  python -m app.restore_admin
```

## Backups

The CronJob writes a dump every six hours, and a release writes one more right
before it changes the database. Each dump has a checksum. A service on the
server copies it to the private S3 bucket, under `postgres/production/`, and
then adds an `.uploaded` file next to it. Copied dumps stay on the server for
14 days.

The server can write to the bucket but not read from it. To download a backup,
use your own AWS access.

## Restore the database

Restore into a second database first. The live one stays untouched until you
have compared both.

1. Find the dumps on the server and choose the last good one:

   ```bash
   volume=$(sudo k3s kubectl -n opsforge-production get pvc postgres-backups -o jsonpath='{.spec.volumeName}')
   sudo sh -c "ls -l /var/lib/rancher/k3s/storage/${volume}_*/ready/*.dump"
   dump=<full path of the chosen dump>
   ```

2. Check that the file is complete:

   ```bash
   sudo sh -c "cd $(dirname "$dump") && sha256sum -c $(basename "$dump" .dump).sha256"
   ```

3. Restore it as `restored`:

   ```bash
   db() { sudo k3s kubectl -n opsforge-production exec -i postgres-0 -- sh -c 'export PGPASSWORD="$POSTGRES_PASSWORD" PGUSER="$POSTGRES_USER" PGHOST=127.0.0.1; '"$1"; }
   db 'createdb restored'
   sudo cat "$dump" | db 'pg_restore -d restored --no-owner --exit-on-error'
   ```

4. Compare both databases:

   ```bash
   for name in '$POSTGRES_DB' restored; do
     db "psql -d $name -Atc 'select (select count(*) from users), (select count(*) from projects), (select version_num from alembic_version)'"
   done
   ```

   Everything that was saved after the dump is missing in `restored`. Decide
   whether that is acceptable before you go on.

5. Switch over. Nobody can use the site during this step:

   ```bash
   app() { sudo k3s kubectl -n argocd patch application opsforge-production --type merge -p "$1"; }
   app '{"spec":{"syncPolicy":{"automated":null}}}'
   sudo k3s kubectl -n opsforge-production scale deployment/opsforge-backend --replicas=0
   sudo k3s kubectl -n opsforge-production rollout status deployment/opsforge-backend
   db 'psql -d postgres -c "alter database \"$POSTGRES_DB\" rename to damaged" -c "alter database restored rename to \"$POSTGRES_DB\""'
   app '{"spec":{"syncPolicy":{"automated":{"prune":true,"selfHeal":true}}}}'
   ```

   Argo CD starts the API again. If the rename says that the database is in use,
   wait until the last API pod and a running backup are gone, then repeat it.

6. Check `/api/health/ready`, sign in and open a project. Keep `damaged` until
   you are sure that nothing else is needed from it.

## Build the server again

A new server costs money, so the owner decides first. Git brings back
everything except the content of the database, the secrets, the OpsMind model
and its knowledge file.

1. Install K3s and Argo CD in the versions of
   [bootstrap-production-ec2.sh](https://github.com/BIRAJ49/OpsForge-GitOps/blob/main/scripts/bootstrap-production-ec2.sh).
   The script was made for the move from Docker Compose and stops on an empty
   server, so take the versions and checksums from it.
2. Create the secrets again from your own copy. `JWT_SECRET_KEY` has to be the
   old one: the saved GitHub and cloud connections are encrypted with it.
3. Give Argo CD read access to OpsForge-GitOps, then apply
   `bootstrap/lean-production-ec2-app.yaml` from there.
4. Download the newest dump from S3 and restore it as described above.
5. Point the Cloudflare tunnel at the new server. Do this last.
6. Set up the backup upload again with
   [upload-gitops-postgres-backups.sh](../deploy/ec2-production/upload-gitops-postgres-backups.sh),
   then OpsMind with its
   [model guide](https://github.com/BIRAJ49/OpsForge-GitOps/blob/main/docs/qwen-inference.md).

## After an incident

Check that the application is `Synced` and `Healthy` again and that a new backup
was copied to S3. Write down what happened, what was lost and how long it took.

## Practise before you need it

The backup files and the restore commands were tried on a small test database on
2027-01-01, but not yet on the server. Run steps 1 to 4 of the restore there once,
and remove the copy with `db 'dropdb restored'`. Also keep a copy of the three
secrets in a safe place outside the server. Without it, a lost server cannot be
rebuilt completely.
