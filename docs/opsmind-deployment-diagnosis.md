# OpsMind deployment diagnosis

From a project Monitoring, Logs, or incident page, choose **Ask OpsMind**,
or select **Deployment diagnosis (metrics, logs and incidents)** inside
OpsMind. Select a project and a 15-, 30-, or 60-minute lookback, then ask
a specific question. Starting from an incident includes that record;
otherwise up to the three latest project incident records are included.

## Evidence and trust

- **Managed deployments:** when enabled by the existing
  `CHATBOT_RUNTIME_ENABLED` setting, OpsMind obtains one verified Argo CD
  application and Kubernetes owner-chain inventory, then requests scoped
  Prometheus metric and Loki log evidence using a shared runtime budget.
  It does not substitute platform-wide or demo data.
- **External deployments:** use the current numeric telemetry snapshot (including
  available HTTP metrics), explicitly enabled historical samples in the selected
  window, and up to 20 shared log lines, limited to 400 characters each.
  Metrics and history preserve measured zero values and unknown measurements.
  No remote credentials or independent cluster/environment attestation are
  available. Stale current snapshots and stale log tails are withheld; retained
  history can be used as historical evidence with a stale indicator.
- **Incidents:** bounded project-owned stored records, including their recorded
  source and timestamps; legacy incident environment is unspecified. Presence
  of an external incident does not establish a verified managed workload cause.
  No incident analysis, rollback, resolution, or healing action is executed.

All sources are collected only for the selected authorized project. Access is
checked before inference and again before saving the response. Unavailable or
partial evidence is identified rather than invented. External reports and
verified managed samples are separate evidence entries; temporal correlation
is not proof of causality.

## Model and retention

Diagnosis sends the bounded evidence to the existing configured OpsMind model.
External log sharing and history remain owner-controlled; disabling, rotating,
or revoking a connection prevents future turns from collecting the removed
data. Log redaction is best effort and cannot guarantee removal of every
credential or personal datum. Only share logs that are appropriate for model
processing. Raw evidence excerpts are ephemeral inputs; evidence metadata and
model answers are stored in the conversation, and answers may summarize earlier
evidence. Deleting a conversation removes its stored messages, not provider-side
logs. An unconfigured or unavailable model returns evidence summaries instead
of claiming diagnosis or a verified fix.

No additional infrastructure, database migration, or live deployment is needed.
