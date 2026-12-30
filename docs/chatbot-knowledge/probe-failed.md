---
title: Readiness or liveness probe fails
domain: kubernetes
---
A failed readiness probe takes the pod out of the service. A failed liveness probe restarts the container.

`connection refused` means that nothing listens on the port of the probe. Check that the app listens on `0.0.0.0` and not on `localhost`, and that its port is the same as `containerPort`. A timeout often means that the app starts slowly: raise `initialDelaySeconds`, or add a startup probe.

The files that OpsForge generates check whether the port is open. They do not call a health address of the app.
