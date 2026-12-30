---
title: Pod stays Pending and is not scheduled
domain: kubernetes
---
A Pending pod has no node to run on yet. The events of `kubectl describe pod <pod> -n <namespace>` say why.

- `Insufficient cpu` or `Insufficient memory`: the resource requests do not fit on any node. Lower the requests or the number of replicas, or add capacity.
- `unbound immediate PersistentVolumeClaims`: the volume does not exist yet. Check the claim with `kubectl get pvc -n <namespace>` and the storage class.
- `untolerated taint`: the node refuses ordinary pods, for example because it runs out of disk space.
