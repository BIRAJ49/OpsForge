# Workspace settings

User-owned settings save the profile display name and preferences (workspace name,
default generation environment, AWS region) in the existing scoped integration
record, with no credentials in that record and no schema change. The Generate
page reads the saved environment and allows a per-project override. Existing
project environments are unchanged.

GitHub OAuth connects and reconnects the user's account, with the scopes `repo` and
`workflow`. Disconnecting, connecting again and deleting the account remove the stored
token and end it at GitHub. When GitHub does not answer, the page says where to end the
permission by hand.
GHCR workflows use the connected GitHub account; no unrelated registry password
can be entered. Verified email is read-only.

A new password needs the current one and ends the login on every other device right
away. Without the current password, the reset by email still works; it ends the logins
on every device in the same way. Deleting an account needs the password too.
It removes the account with its projects, files, chats and connections for good. Log
entries stay without the person's name, address or browser. Copies in backups go within
90 days. The [runbook](production-runbook.md#how-long-data-is-kept) lists how long each
kind of data is kept, and how to answer a request for personal data. Repositories are not
touched. Admin accounts cannot be deleted this way.

A project whose application is registered with Argo CD cannot be deleted, and neither
can the account that owns it: nobody could manage the running app any more. OpsForge has
no right to delete anything in the cluster, so an operator does it first. The
application, its Argo CD project and its namespace all have the name of the project's
namespace. Deleting the namespace deletes the data of the app too:

```bash
kubectl -n argocd delete application,appproject <namespace>
kubectl delete namespace <namespace>
```

Platform Kubernetes, Argo CD and AI credentials are operator-managed, not exposed
in personal settings. The page links to project monitoring, infrastructure,
OpsMind and incident history.

One switch turns the [emails about apps](email-alerts.md) on and off. It is only shown
when this server can send email; otherwise the page says that it cannot.
