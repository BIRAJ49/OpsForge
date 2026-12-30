---
title: Autoscaler (HPA) shows unknown or does not scale
domain: kubernetes
---
`kubectl get hpa -n <namespace>` shows `<unknown>` when the autoscaler gets no measurements. It needs the metrics server, and every container needs a CPU request, because the target is a percentage of the request.

If the number of pods does not grow, check whether the maximum is reached. If a changed number of replicas jumps back, the autoscaler has set it: change the minimum and maximum of the autoscaler instead.

An app that keeps its data in SQLite must run with one pod. OpsForge generates no autoscaler for it.
