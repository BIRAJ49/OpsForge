# Workspace settings

User-owned settings save the profile display name and preferences (workspace name,
default generation environment, AWS region) in the existing scoped integration
record, with no credentials in that record and no schema change. The Generate
page reads the saved environment and allows a per-project override. Existing
project environments are unchanged.

GitHub OAuth connects and reconnects the user's account; disconnect removes the
stored OpsForge token. Revoke the grant separately in GitHub if desired.
GHCR workflows use the connected GitHub account; no unrelated registry password
can be entered. Verified email is read-only; password reset uses the existing
email verification flow.

Platform Kubernetes, Argo CD and AI credentials are operator-managed, not exposed
in personal settings. The page links to project monitoring, infrastructure,
OpsMind and incident history. Unsupported notification delivery is identified
rather than presenting switches that do not send notifications.
