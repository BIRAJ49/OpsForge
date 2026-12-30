---
title: Argo CD is synced, but the app is Degraded or Progressing
domain: gitops
---
Synced only says that the files were applied. Degraded means that a resource does not work, usually because its pods do not become ready. Progressing means that the rollout is still going on. If it stays that way for more than ten minutes, treat it like Degraded.

Open the project on the Kubernetes page, find the pod that is not ready and read its events and log. The most common reasons are an image that cannot be pulled, a missing setting and a failing probe. To get back to a working version, preview a rollback on the GitOps page.
