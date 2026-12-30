---
title: Website shows 404, 502, 503 or 504
domain: kubernetes
---
- 404 from the ingress: no rule matches the host or path. Check the host in the ingress file and `ingressClassName`. The generated files use `nginx`. K3s and k3d come with Traefik, so change it to `traefik` there, or install ingress-nginx.
- 502: the pod refuses the connection. Compare the target port of the Service with the port the app listens on.
- 503: the Service has no ready pod. Check `kubectl get endpointslices -n <namespace>` and the readiness probe.
- 504: the app answered too slowly.

If the name does not resolve at all, check the DNS record. For a `.local` test address, add it to `/etc/hosts`.
