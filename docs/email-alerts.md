# Email alerts for apps

OpsForge emails the owner of a project when its app goes down, when it stops
reporting, and when it works again. Nobody has to keep the Monitoring page open.

## Which apps are watched

Every project that has Monitoring switched on and shows live data:

- apps that send reports with the [external reporter](external-project-monitoring.md);
- apps that this server deploys into their own namespace, when `MONITORING_MODE` is
  `prometheus`. Two Prometheus queries cover all of them.

A project without either has no data, so there is nothing to send an email about.

## When an email goes out

OpsForge looks at the apps every minute.

| Email | When |
| --- | --- |
| `shop is down` | No pod has been ready for 3 minutes, or the app has no pods at all. |
| `Part of shop is down` | A Deployment, StatefulSet or DaemonSet has had no ready pod for 3 minutes, and another one still has. So a database that runs does not hide that the app is down. |
| `No reports from shop` | Reports came regularly for at least 10 minutes, and then none for about 7 minutes. The app, its server or only the reporter may have stopped. |
| `shop works again` | Pods have been ready again for 3 minutes. Only sent after one of the other emails. |

A restart or a new version usually takes less than 3 minutes, so it causes no email. A
part that has at least one ready pod still works and causes none either.

To keep an app that keeps crashing from filling the inbox:

- the next problem is reported at the earliest 15 minutes after `works again`;
- each account gets at most 20 of these emails in 24 hours. An app that was reported as
  down is still announced when it works again.

An email that the mail server refuses is tried again after 10 minutes. The audit log
lists the emails that were sent, without their text.

## Switching the emails on and off

They are on by default. The owner switches them off under **Settings → Account and
defaults**, or for one project by switching off its monitoring. Disconnecting a reporter
also ends the emails about it.

The server needs a mail account: `EMAIL_PROVIDER=resend` with `RESEND_API_KEY`, or
`EMAIL_PROVIDER=smtp` with `SMTP_HOST`. Without one nothing is checked, and Settings says
that this server cannot send email. The links in the emails use `FRONTEND_URL`.

## Limits

- OpsForge cannot send an email while its own server is off. Use an uptime check outside
  of that server for OpsForge itself.
- A reporter counts the parts of an app but sends no names, so its email does not say
  which part is down. It only knows parts that have pods: a Deployment whose pods cannot
  be created at all is missing in the count.
- A reporter that was installed before it counted parts sends only numbers of pods. Then
  one ready pod is enough for the app to count as working. Run the command from the
  Monitoring page again to replace the reporter.
- Reports are self-reported numbers. The emails record no incident and restart nothing.
- An app with ready pods can still answer with errors. These emails do not notice that.

## How it is stored

`app_alerts` has one row per watched app: its last state, since when, and what the owner
was told. The check runs inside the backend. When two backends run during an update, the
row lock keeps the second from sending the same email again.
