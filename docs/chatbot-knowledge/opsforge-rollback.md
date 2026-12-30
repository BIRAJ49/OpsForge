---
title: Roll back, restart or scale a project in OpsForge
domain: opsforge
---
Request a restart, a new number of replicas or a rollback on the Healing actions page. Nothing happens until somebody executes the request. In production, an admin has to approve it first.

- A restart replaces the pods and keeps the version.
- Scaling and rolling back open a pull request. The cluster changes after you merge it.

If the branch has changed since the request, it is rejected: create a new one. OpsMind can explain these steps, but it cannot carry them out.
