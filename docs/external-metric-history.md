# Bounded external metric history

The external reporter still sends the latest numeric observation using its existing project-bound write-only token. In **Operations → Monitoring → External deployment monitoring → External metric history**, the owner can explicitly enable retention. No new reporter, storage service, background scheduler, or schema migration is required.

## Retention and resource budget

- Disabled by default, including after credential rotation. Enabling retains future accepted observations only; it does not backfill older reports.
- Keep the latest actual report in each five-minute UTC bucket, for up to six hours, with at most 72 retained points and a **24 KiB compact JSON history cap per opted-in project**. The original current snapshot remains present even if history is off. The cap excludes JSON encoding overhead, database page/transaction/WAL overhead and backups. This is a logical bound, not a physical storage quota.
- The server stores the compact ring in an internal versioned key of the existing telemetry JSON field. The latest snapshot endpoint strips the internal key. No network identifiers, labels, raw logs, credentials or arbitrary data are accepted. Current reports retain the existing 2 KiB body limit and minimum 30-second interval.
- One existing row is updated per accepted report. The history update and owner retention changes serialize on the connection row in PostgreSQL; the existing conditional credential/interval checks still apply. This intentionally favors a small bounded initial history over a new database or additional migration while other telemetry changes are under review. Rewriting a larger JSON row may increase transaction/WAL traffic. At the theoretical 24 KiB history cap and the 30-second minimum interval, the history portion alone accounts for up to 2,880 logical rewrites/day (67.5 MiB/day per enabled project), or up to 33.75 MiB/day at a 60-second interval. These are logical serialization upper bounds, not estimates of physical disk growth, WAL, or AWS charges. Review projected enabled-project count, actual database usage and write volume on the existing production capacity **before enabling live collection**; choose a lower report frequency or keep retention off if capacity is insufficient.
- Older observations are excluded from reads after the rolling window; physical removal occurs on the next accepted report, explicit disable, credential rotation/revocation, or deletion of the project. Database history/backups may retain earlier contents according to their own retention policies. There is no guaranteed physical deletion TTL. An older app version on rollback may overwrite the ring and lose retained history.

## What the charts represent

The selectable one-hour and six-hour views show observed pod counts/readiness, cumulative container restart count, CPU cores and memory MiB. When external application HTTP metric reporting is available in the deployed release, request rate, HTTP 5xx percentage and p95 latency are also retained. Old reporters and missing measurements yield unknown values, not zeros. Only measured zero is plotted at zero. Unreported buckets appear as gaps; samples are not averaged, interpolated or treated as sustained health evidence. The chart can show retained historical observations when the reporter is stale and explicitly labels them as such; project monitoring disabled hides history. Refresh the chart on demand to update the as-of timestamp.

## Authorization and lifecycle

- GET `/api/monitoring/projects/{project_id}/external-history` follows authorized project read access. The project owner alone can POST (enable) or DELETE (disable and clear). The response is no-store.
- The separate reporter credential cannot read or toggle history. The retention control is audited without tokens or metrics. An incoming reporter cannot provide history metadata or timestamps; sample receipt timestamps come from the server.
- Rotation resets history opt-in and clears the ring. Revocation deletes the connection and its history. Disabling retention preserves the ordinary latest snapshot. When monitoring is disabled, the owner can still clear retained history if a connection exists.
- Historic readings are self-reported, unverified workload observations. They are not automatic alert rules, verified diagnostics or authority for healing.

## Acceptance before live activation

On an approved controlled external workload, enable history, submit numeric reports across different buckets, check same-bucket replacement, gaps, missing values, the bounded window, stale readings, cross-project denial and disable/rotation/revocation. Review storage/WAL impact before increasing enabled projects or collection cadence. No production resources or data are modified by this PR.
