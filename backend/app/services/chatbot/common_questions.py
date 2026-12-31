"""Shows an approved guide for a common question, without asking the model.

Every word of the message has to be known, so that the question is clear. "why does my
pod keep restarting" gets its guide. "why does my pod restart after I changed the port"
says more than the guide knows, and goes to the model.
"""

import sqlite3
from itertools import groupby

from app.core.config import settings
from app.services.chatbot.knowledge.index import find_document, knowledge_evidence
from app.services.chatbot.knowledge.retrieval import configured
from app.services.chatbot.small_talk import MAX_CHARS, normalize
from app.services.chatbot.spelling import correct

FOLLOW_UP = (
    "If the steps above didn't help, paste the exact error or attach the log, and I'll "
    "look at it."
)

# Words that change nothing about what is asked.
FILLER = frozenset(
    "a after again always am an and are at been but by can constantly continuously "
    "could debug did do does during explain fix for from get gets getting give gives "
    "giving had has have hello help hey hi how http i im in into is it its just keep keeps "
    "me mean means my now of on or our please repeatedly resolve return returning returns "
    "say saying says see should show showing shows so solve still that the their there "
    "this to troubleshoot was we were what whats when where while why will with would you "
    "your opsmind opsforge".split()
)
SAME_WORD = {
    **dict.fromkeys(("cannot", "cant", "unable", "couldnt"), "not"),
    **dict.fromkeys(("dont", "doesnt", "didnt", "isnt", "wont"), "not"),
    **dict.fromkeys(("fails", "failed", "failing", "failure", "failures"), "fail"),
    **dict.fromkeys(
        ("postgres", "postgresql", "mysql", "mongodb", "redis"), "database"
    ),
    **dict.fromkeys(("db", "databases"), "database"),
    **dict.fromkeys(("connecting", "connects"), "connect"),
    **dict.fromkeys(("env", "environmental"), "environment"),
    **dict.fromkeys(("var", "vars", "variables"), "variable"),
    **dict.fromkeys(("k8s", "kube"), "kubernetes"),
    "argo": "argocd",
    "apps": "app",
    "containers": "container",
    "deploying": "deploy",
    "images": "image",
    "pods": "pod",
    "probes": "probe",
    "projects": "project",
    "pushing": "push",
    "repo": "repository",
    "rollback": "roll back",
}
# Words that look like a misspelled one of the questions, but mean something else.
OTHER_WORDS = frozenset(
    "cached caching dataset datasets exists order replies restaurant restaurants "
    "restored restricted sale sales scanned scanning secure sqlite stack star started "
    "stats".split()
)
# These can mean a failure, as in "image pull error", or add nothing, as in "502 error".
PROBLEM = frozenset("error errors issue issues problem problems".split())

NAMES = ("app", "backend", "frontend", "api")
# What {it} stands for in the phrases below.
SUBJECTS = (
    *NAMES,
    *(f"{name} {kind}" for name in NAMES for kind in ("pod", "container")),
    *("pod", "container", "application", "website", "site", "deployment"),
    *("kubernetes pod", "kubernetes deployment"),
)

PHRASES = {
    "crash-loop": "crashloopbackoff|crash loop|crash loop back off"
    "|{it} crashloopbackoff|crashloopbackoff {it}|{it} crash loop"
    "|{it} crash loop back off|{it} restarting|{it} restarts|{it} restart"
    "|{it} restart loop|{it} crashing|{it} crashes|{it} crash|{it} crashed|{it} restarted",
    "image-pull": "imagepullbackoff|errimagepull|image pull back off"
    "|image pull error|image pull failed|{it} imagepullbackoff|imagepullbackoff {it}"
    "|{it} errimagepull|errimagepull {it}|{it} image pull error|failed to pull image"
    "|cannot pull image|cannot pull the image from ghcr|{it} cannot pull image"
    "|image cannot be pulled|image not pulling",
    "out-of-memory": "oomkilled|oom killed|oom|out of memory"
    "|out of memory error|{it} oomkilled|oomkilled {it}|{it} oom killed"
    "|{it} out of memory|{it} runs out of memory|{it} running out of memory"
    "|{it} uses too much memory|{it} using too much memory|{it} killed out of memory"
    "|exit code 137|{it} exit code 137",
    "pending-pod": "{it} pending|{it} stuck pending"
    "|{it} stuck in pending state|{it} pending state|{it} not scheduled"
    "|{it} unschedulable|{it} cannot be scheduled|failedscheduling|pending pod",
    "probe-failed": "probe failed|readiness probe failed"
    "|liveness probe failed|startup probe failed|readiness probe error"
    "|liveness probe error|readiness probe failed connection refused"
    "|liveness probe failed connection refused|health check failed"
    "|{it} health check failed|{it} readiness probe failed|{it} liveness probe failed"
    "|{it} not ready|{it} not becoming ready",
    "permission-denied": "{it} permission denied"
    "|permission denied error in container|permission denied when writing a file"
    "|{it} permission denied when writing a file|read only file system"
    "|{it} read only file system|{it} cannot write files|{it} cannot write to disk",
    "missing-settings": "createcontainerconfigerror"
    "|{it} createcontainerconfigerror|environment variable missing"
    "|missing environment variable|environment variable not set"
    "|environment variable not found|environment variable not working|secret missing"
    "|missing secret|secret not found|configmap not found|configmap missing",
    "database-connection": "cannot connect to database"
    "|{it} cannot connect to database|{it} not connected to database"
    "|{it} cannot reach database|cannot reach database|database connection error"
    "|database connection failed|database connection refused"
    "|{it} database connection error|{it} database connection failed"
    "|database not connecting|database password authentication failed"
    "|password authentication failed|could not translate host name",
    "ingress-errors": "502|502 bad gateway|bad gateway|503"
    "|503 service unavailable|504|504 gateway timeout|504 gateway time out"
    "|gateway timeout|{it} 502|502 {it}|503 {it}|504 {it}|502 bad gateway {it}"
    "|{it} 502 bad gateway|{it} bad gateway|{it} 503|{it} 503 service unavailable"
    "|{it} 504|{it} 504 gateway timeout|ingress 404|ingress 502|ingress 503"
    "|ingress 504|ingress not working|ingress error|nginx 502|nginx 502 bad gateway"
    "|website 404|site 404",
    "autoscaler-unknown": "hpa unknown|hpa targets unknown"
    "|autoscaler unknown|hpa not scaling|hpa not working|autoscaler not scaling"
    "|autoscaler not working",
    "ci-publish": "github actions failed|github actions error"
    "|github actions workflow failed|github actions build failed"
    "|github actions cannot push image|github actions cannot push image to ghcr"
    "|github actions cannot build image|github actions not working|workflow failed"
    "|ci failed|ci pipeline failed|pipeline failed|cannot push image to ghcr"
    "|npm ci failed|npm ci error",
    "docker-build": "docker build failed|docker build error"
    "|docker build failed copy failed|docker image build failed"
    "|docker image not building|docker image does not build|cannot build docker image"
    "|image build failed|image does not build|copy failed|dockerfile not building"
    "|dockerfile error|exec format error|no space left on device",
    "gitops-degraded": "argo cd degraded|{it} degraded"
    "|{it} degraded but synced|{it} synced but degraded|argo cd synced but degraded"
    "|argo cd {it} degraded|{it} progressing|{it} stuck progressing"
    "|argo cd progressing|argo cd stuck progressing",
    "gitops-drift": "outofsync|out of sync|argo cd outofsync"
    "|argo cd out of sync|{it} outofsync|{it} out of sync|argo cd {it} outofsync"
    "|argo cd {it} out of sync|argo cd comparisonerror|comparisonerror",
    "opsforge-create": "create project|create new project"
    "|create a project in opsforge|start new project|start project|add project"
    "|add new project|upload project|upload my code|upload zip|upload zip file"
    "|upload zip project|upload repository|import project|import repository"
    "|import github repository|import project from github|generate files"
    "|generate project|generate devops files|generate deployment files",
    "opsforge-push": "push files to github|push generated files to github"
    "|push project to github|push code to github|push to github|push files"
    "|connect github|connect github account|connect my account to github"
    "|github push failed|push to github failed|cannot push to github"
    "|cannot push files to github",
    "opsforge-deploy": "deploy|deploy project|deploy app"
    "|deploy application|deploy project with argo cd|deploy app with argo cd"
    "|register project gitops",
    "opsforge-rollback": "roll back|roll back project|roll back app"
    "|roll back deployment|roll back to previous version|roll back to older version"
    "|go back to previous version|go back to older version|go back to old version"
    "|restart project|restart app|restart pod|restart deployment|scale project"
    "|scale app|scale deployment|change number of replicas|change replicas"
    "|increase replicas|increase number of replicas",
    "opsforge-monitoring": "logs|project logs|app logs"
    "|logs of project|logs of app|view logs|view project logs|view app logs|check logs"
    "|check project logs|check app logs|find logs|monitor project|monitor app"
    "|project metrics|app metrics|metrics of project|metrics of app|view metrics"
    "|check metrics",
}


def _words(text: str) -> list[str]:
    return normalize(text).replace("argo cd", "argocd").split()


# The words that a misspelled one can stand for.
KNOWN = frozenset(
    word
    for text in (*PHRASES.values(), *SUBJECTS)
    for word in _words(text.replace("|", " ").replace("{it}", " "))
).union(FILLER, PROBLEM, SAME_WORD, OTHER_WORDS)


def _key(text: str, problem: str) -> str:
    """The words that matter, in their order: "restart pod" is not "pod restarts"."""
    words = [SAME_WORD.get(word, word) for word in correct(_words(text), KNOWN)]
    words = [problem if word in PROBLEM else word for word in words]
    words = [word for word in words if word and word not in FILLER]
    # "the postgres database" is one thing.
    return " ".join(word for word, _ in groupby(words))


def _keys(text: str) -> tuple[str, str]:
    return _key(text, "fail"), _key(text, "")


def _guides() -> dict[str, str]:
    known = {}
    for guide, phrases in PHRASES.items():
        for phrase in phrases.split("|"):
            subjects = SUBJECTS if "{it}" in phrase else ("",)
            for subject in subjects:
                known[_key(phrase.replace("{it}", subject), "fail")] = guide
    return known


GUIDES = _guides()


def find_guide(question: str) -> str | None:
    """The name of the guide that the whole message asks for, if there is one."""
    if len(question) > MAX_CHARS:
        return None
    return next((GUIDES[key] for key in _keys(question) if key in GUIDES), None)


def common_question_reply(
    question: str, history: list[dict]
) -> tuple[str, list[dict]] | None:
    """The guide and its source. Asked again, the question needs more than the guide."""
    guide = find_guide(question)
    if guide is None or not configured():
        return None
    try:
        matches, version = find_document(settings.CHATBOT_KNOWLEDGE_PATH, guide)
        evidence, _ = knowledge_evidence(matches, version)
    except (OSError, ValueError, sqlite3.Error):
        return None
    if not matches:
        return None
    heading = f"**{matches[0]['title']}**\n\n"
    answers = [turn["answer"] for turn in history]
    if not any(answer.startswith(heading) for answer in answers):
        return heading + matches[0]["content"], evidence
    # The third time the model has a try, which also gets the guide.
    return None if FOLLOW_UP in answers else (FOLLOW_UP, [])
