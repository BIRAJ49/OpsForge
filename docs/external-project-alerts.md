# External workload alerts and incidents

In **Operations → Monitoring**, the selected project's **External workload alerts** card evaluates the latest external numeric telemetry report. These are self-reported workload conditions, separate from managed Prometheus firing alerts. No new agent, service, alert store, or database migration is required.

## Initial conditions

| Condition | Suggested severity | Interpretation |
| --- | --- | --- |
| No active pods reported | Low | May be an intentional scale-to-zero observation. |
| Some observed pods are not ready | Medium | Readiness requires investigation. |
| Observed pods exist but none are ready | High | Workload readiness appears degraded; application availability and cause are not verified. |

The server derives these conditions from the existing bounded numeric report. Zero unready pods does not prove that the application is healthy. No CPU or memory threshold is assumed without resource limits, and cumulative restart counts are not treated as measured restart rates. An absent, disabled, disconnected, or stale report is not shown as healthy. Reports at least two minutes old cannot create an alert record.

## Manual incident review

The project owner explicitly confirms **Record external incident**; the backend verifies the latest report and rejects outdated observation IDs. A repeated recording of the same report is idempotent, and a still-open or investigating incident is reused for subsequent reports of the same condition. The original recorded numeric evidence is retained; after resolving a record, a newer observation can open another. Disconnecting or rotating the reporter does not erase historical incident records. No automatic resolution or automatic incident generation occurs. The owner can get an [email](email-alerts.md) about the same reports.

- Read: GET `/api/monitoring/projects/{project_id}/external-alerts`, authorized project access only.
- Record: POST `/api/monitoring/projects/{project_id}/external-alerts/{alert_id}/incident`, project owner only; returns 201 for newly recorded or 200 for reused incident.
- The write-only reporter token cannot read alerts or create incidents. Alert IDs are derived by the server from the project, condition and receipt time; callers cannot supply incident evidence.
- Recorded incidents use source `external_reporter`, display **External · self-reported** in project history and investigation evidence, and can be reviewed or manually resolved on the Incidents page. Their evidence cannot be changed with the incident PATCH API.
- Incident analysis, restart, rollback and linked healing requests are blocked for these records. They are not verified root causes or evidence authorizing automated remediation. Manual resolution does not confirm recovery.

## Acceptance

On an approved controlled external workload, submit healthy, partially ready, fully unready and zero-pod reports. Verify the UI distinguishes fresh, stale and missing data, an owner can confirm an incident, another project and reporter credential cannot read or record it, and healing/rollback are denied. Review resource impact before live scheduled reporting. This implementation does not activate a production deployment or external Prometheus integration.
