---
title: See metrics and logs of a project in OpsForge
domain: opsforge
---
Projects that are registered on the GitOps page show their pods, CPU, memory, restarts and alerts on the Monitoring page, and their output on the Logs page.

An app in a cluster of your own can report too: open the project on the Monitoring page, connect an external reporter and run `scripts/report-project-telemetry.py` from the OpsForge repository with the token it shows. The script needs read access to one namespace only. A report that is older than two minutes counts as out of date. Sharing logs has to be turned on separately.

Requests per second, errors and response times only appear when the app offers Prometheus metrics and an admin has allowed collecting them.
