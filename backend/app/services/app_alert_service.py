"""Email the owner when an app goes down, goes silent or works again.

Nothing here verifies, records or repairs anything: it passes on what the Monitoring
page already shows, so nobody has to keep that page open.
"""

import asyncio
from collections import defaultdict
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html import escape
from json import dumps

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.email import EmailContent, email_available, send_email
from app.core.logging import log_failure
from app.models.app_alert import AppAlert
from app.models.audit_log import AuditLog
from app.models.project import Project
from app.models.project_telemetry import ProjectTelemetryConnection
from app.models.user import User
from app.services.audit_service import record_audit
from app.services.monitoring_service import _prometheus_get
from app.services.namespace_service import PROJECT_NAMESPACE_PATTERN
from app.services.project_telemetry_connection_service import STALE_AFTER
from app.utils.clock import as_utc

UP, DOWN, SILENT = "up", "down", "silent"

CHECK_SECONDS = 60
# A restart or a new version takes a moment. Only what lasts is worth an email.
HOLD = timedelta(minutes=3)
SILENCE = timedelta(minutes=5)
# A report sent by hand now and then says nothing when the next one does not come.
REGULAR = timedelta(minutes=10)
# An app that keeps crashing must not fill the inbox.
PAUSE_AFTER_RECOVERY = timedelta(minutes=15)
RETRY_AFTER = timedelta(minutes=10)
# Codes for logging in go through the same mail account, which has a limit of its own.
DAILY_LIMIT = 20

AUDIT_ACTIONS = {
    DOWN: "App down email",
    SILENT: "App silent email",
    UP: "App recovered email",
}
SUBJECTS = {
    DOWN: "{app} is down",
    SILENT: "No reports from {app}",
    UP: "{app} works again",
}
PART_DOWN = "Part of {app} is down"
NAMESPACES = f"{{namespace=~{dumps(PROJECT_NAMESPACE_PATTERN.pattern)}}}"
WANTED_PODS = (
    f"kube_deployment_spec_replicas{NAMESPACES} > 0"
    f" or kube_statefulset_replicas{NAMESPACES} > 0"
)
AVAILABLE_PODS = (
    f"kube_deployment_status_replicas_available{NAMESPACES} > 0"
    f" or kube_statefulset_status_replicas_ready{NAMESPACES} > 0"
)


@dataclass(frozen=True)
class Observation:
    state: str
    detail: str
    subject: str = ""


def _workloads(query: str) -> dict[str, set[str]]:
    found = defaultdict(set)
    for row in _prometheus_get("/api/v1/query", {"query": query}).get("result") or []:
        labels = row["metric"]
        name = labels.get("deployment") or labels["statefulset"]
        found[labels["namespace"]].add(name)
    return found


def _deployed_app(missing: list[str], parts: int) -> Observation:
    if not missing:
        return Observation(UP, "All of its parts have pods.")
    return Observation(
        DOWN,
        f"No pod is available for: {', '.join(missing)}.",
        SUBJECTS[DOWN] if len(missing) == parts else PART_DOWN,
    )


def _deployed_apps() -> dict[str, Observation]:
    """The apps that this server deploys, by namespace, in two queries for all of them."""
    if settings.MONITORING_MODE != "prometheus":
        return {}
    wanted, available = _workloads(WANTED_PODS), _workloads(AVAILABLE_PODS)
    observations = {}
    for namespace, names in wanted.items():
        missing = sorted(names - available.get(namespace, set()))
        observations[namespace] = _deployed_app(missing, len(names))
    return observations


def _reported_app(
    connection: ProjectTelemetryConnection | None, now: datetime
) -> Observation | None:
    """An app in a cluster of the owner, as its reporter last described it."""
    if connection is None or connection.received_at is None:
        return None
    received_at = as_utc(connection.received_at)
    if now - received_at >= STALE_AFTER:
        return Observation(
            SILENT,
            f"The last report came on {_time(received_at)}. The app, its server or only"
            " the reporter may have stopped. OpsForge cannot tell which. If you stopped"
            " the reporter on purpose, disconnect it on the Monitoring page.",
        )
    pods, ready = connection.snapshot["pod_count"], connection.snapshot["ready_pods"]
    # A reporter from before this was counted does not say it.
    parts = connection.snapshot.get("workload_count") or 0
    broken = parts - (connection.snapshot.get("ready_workloads") or 0)
    if ready and broken:
        return Observation(
            DOWN,
            f"{broken} of its {parts} parts {'has' if broken == 1 else 'have'} no ready"
            " pod. A part is, for example, a Deployment or a StatefulSet. To see which"
            " one it is, run kubectl get pods in the namespace of the app.",
            PART_DOWN,
        )
    if ready:
        return Observation(UP, f"Ready pods: {ready} of {pods}.")
    if pods:
        return Observation(DOWN, f"Ready pods: 0 of {pods}.")
    return Observation(
        DOWN,
        "It has no running pods. If you stopped it on purpose, you can ignore this"
        " email.",
    )


def _time(value: datetime) -> str:
    return f"{value:%d %B %Y at %H:%M} UTC"


def _remember(row: AppAlert, state: str, now: datetime) -> None:
    if state == SILENT:
        row.silent_since = row.silent_since or now
        return
    if row.silent_since is not None:
        if now - as_utc(row.silent_since) >= SILENCE:
            row.live_since = now
            if row.told == SILENT:
                row.state_since = now
        row.silent_since = None
    if state != row.state:
        row.state, row.state_since = state, now


def _is_news(row: AppAlert, state: str, now: datetime) -> bool:
    """Whether the owner does not know this yet, and it has lasted long enough."""
    if row.email_after is not None and now < as_utc(row.email_after):
        return False
    if state == SILENT:
        since = as_utc(row.silent_since)
        regular = since - as_utc(row.live_since) >= REGULAR
        return row.told is None and regular and now - since >= SILENCE
    if now - as_utc(row.state_since) < HOLD:
        return False
    return row.told != DOWN if state == DOWN else row.told is not None


def _limit_reached(db: Session, owner: User) -> bool:
    sent = db.scalar(
        select(func.count(AuditLog.id)).where(
            AuditLog.user_id == owner.id,
            AuditLog.action.in_(AUDIT_ACTIONS.values()),
            AuditLog.created_at > datetime.now(UTC) - timedelta(days=1),
        )
    )
    return sent >= DAILY_LIMIT


def _content(project: Project, observation: Observation, now: datetime) -> EmailContent:
    # A name can hold any character, but a subject has only one line.
    app = " ".join(project.name.split())
    subject = (observation.subject or SUBJECTS[observation.state]).format(app=app)
    site = settings.FRONTEND_URL.rstrip("/")
    monitoring = f"{site}/app/monitoring?project={project.id}"
    preferences = f"{site}/app/settings"
    seen = f"Checked on {_time(now)}."
    reason = "You get this email because the project is yours."
    return EmailContent(
        subject=subject,
        text=(
            f"{subject}\n\n{observation.detail}\n{seen}\n\n"
            f"Open Monitoring: {monitoring}\n\n"
            f"{reason} Turn these emails off in Settings: {preferences}\n"
        ),
        html=f"""
    <div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;padding:24px;color:#0f172a">
      <h2 style="margin:0 0 12px">{escape(subject)}</h2>
      <p style="font-size:15px;line-height:1.6">{escape(observation.detail)}</p>
      <p style="font-size:15px;line-height:1.6">{seen}</p>
      <p style="font-size:15px;margin:24px 0"><a href="{escape(monitoring)}">Open Monitoring</a></p>
      <p style="font-size:13px;color:#64748b">{reason} Turn these emails off in <a href="{escape(preferences)}">Settings</a>.</p>
    </div>
    """,
    )


def _tell_owner(
    db: Session, project: Project, row: AppAlert, seen: Observation, now: datetime
) -> None:
    # An app that works again is always announced: the owner still thinks it is down.
    if seen.state != UP and _limit_reached(db, project.owner):
        return
    if not send_email(project.owner.email, "app-alert", _content(project, seen, now)):
        row.email_after = now + RETRY_AFTER
        return
    row.told = None if seen.state == UP else seen.state
    row.email_after = now + PAUSE_AFTER_RECOVERY if seen.state == UP else None
    record_audit(
        db,
        user_id=project.owner_id,
        action=AUDIT_ACTIONS[seen.state],
        resource_type="project",
        resource_id=project.id,
    )


def _check_app(
    db: Session, project_id: int, deployed: dict[str, Observation], now: datetime
) -> None:
    project = db.get(Project, project_id)
    if project is None:
        return
    connection = db.get(ProjectTelemetryConnection, project_id)
    seen = deployed.get(project.namespace) or _reported_app(connection, now)
    if seen is None:
        return
    # While a new version starts, two servers check. The second waits and sees the result.
    row = db.get(AppAlert, project_id, with_for_update=True)
    if row is None:
        if seen.state == SILENT:
            return
        row = AppAlert(
            project_id=project_id, state=seen.state, state_since=now, live_since=now
        )
        db.add(row)
    _remember(row, seen.state, now)
    if _is_news(row, seen.state, now):
        _tell_owner(db, project, row, seen, now)


def check_apps(deployed: dict[str, Observation], now: datetime | None = None) -> None:
    """Look at every app once, and send the emails that are due."""
    now = now or datetime.now(UTC)
    wanted = (
        select(Project.id)
        .join(User, Project.owner_id == User.id)
        .where(
            Project.monitoring_enabled,
            User.email_alerts,
            User.is_active,
            User.is_verified,
        )
    )
    with SessionLocal() as db:
        # Whoever switches this on again starts afresh.
        db.execute(delete(AppAlert).where(AppAlert.project_id.not_in(wanted)))
        db.commit()
        project_ids = db.scalars(
            wanted.outerjoin(
                ProjectTelemetryConnection,
                ProjectTelemetryConnection.project_id == Project.id,
            ).where(
                or_(
                    ProjectTelemetryConnection.received_at.is_not(None),
                    Project.namespace.in_(deployed),
                )
            )
        ).all()
    for project_id in project_ids:
        with SessionLocal() as db:
            try:
                _check_app(db, project_id, deployed, now)
                db.commit()
            except SQLAlchemyError as exc:
                log_failure("App check failed", exc)


class _Watch:
    """Reads the cluster and checks the apps, and logs a lasting problem only once."""

    def __init__(self) -> None:
        self.cluster_failed = False

    def deployed_apps(self) -> dict[str, Observation]:
        try:
            observations = _deployed_apps()
        except Exception as exc:
            if not self.cluster_failed:
                log_failure("Deployed apps cannot be checked", exc)
            self.cluster_failed = True
            return {}
        self.cluster_failed = False
        return observations

    def check(self) -> None:
        check_apps(self.deployed_apps())

    async def run(self) -> None:
        while True:
            await asyncio.sleep(CHECK_SECONDS)
            try:
                await run_in_threadpool(self.check)
            except Exception as exc:
                log_failure("App checks failed", exc)


@asynccontextmanager
async def watching_apps():
    """Check the apps for as long as the server runs, if it can send email."""
    if not email_available():
        yield
        return
    task = asyncio.create_task(_Watch().run())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
