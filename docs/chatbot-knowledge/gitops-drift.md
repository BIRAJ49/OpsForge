---
title: Argo CD shows OutOfSync
domain: gitops
---
OutOfSync means that the cluster differs from the files in Git. It does not say whether the app works; that is the health status.

Look at the difference of the listed resource. If Git is right, sync the application. If the cluster was changed by hand, bring that change to Git, or it will be undone. If a resource goes out of sync again and again, something else changes it, for example an autoscaler that sets the number of replicas.

`ComparisonError` means that Argo CD cannot read the files: check the address of the repository, the branch, the folder, and access to a private repository.
