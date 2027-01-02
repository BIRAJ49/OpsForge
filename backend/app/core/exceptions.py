from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from httpx import RequestError, TimeoutException
from sqlalchemy.exc import DBAPIError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import settings
from app.core.logging import log_failure
from app.core.response import error_response
from app.services.unsupported_stack_service import NoTemplateError

ERRORS = {
    400: ("BAD_REQUEST", "Invalid request"),
    401: ("UNAUTHORIZED", "Authentication required"),
    403: ("FORBIDDEN", "Access denied"),
    404: ("NOT_FOUND", "Resource not found"),
    405: ("METHOD_NOT_ALLOWED", "Method not allowed"),
    408: ("REQUEST_TIMEOUT", "The request took too long"),
    409: ("CONFLICT", "Request conflicts with the current state"),
    413: ("PAYLOAD_TOO_LARGE", "Request is too large"),
    422: ("VALIDATION_ERROR", "Validation failed"),
    429: ("RATE_LIMITED", "Too many requests"),
    500: ("INTERNAL_SERVER_ERROR", "Internal server error"),
    502: ("UPSTREAM_FAILURE", "An external service failed"),
    503: ("SERVICE_UNAVAILABLE", "Service temporarily unavailable"),
    504: ("UPSTREAM_TIMEOUT", "An external service timed out"),
}

TOO_LONG_FOR_ITS_COLUMN = "22001"

SMALLER_CODE = "Leave out folders that are not source code, such as node_modules."
CODE_TOO_LARGE = (
    "CODE_TOO_LARGE",
    f"This code is larger than {settings.MAX_UPLOAD_SIZE_MB} MB. {SMALLER_CODE}",
)
TOO_MANY_FILES = (
    "TOO_MANY_FILES",
    f"This code has more than {settings.MAX_UPLOAD_FILE_COUNT} files. {SMALLER_CODE}",
)

GITHUB_PUSH_ERRORS = {
    (429, "GitHub allows no more requests"): (
        "GITHUB_BUSY",
        "GitHub answers no more requests for now. Try again in an hour.",
    ),
    (409, "Another push is running"): (
        "GITHUB_PUSH_RUNNING",
        "Another push of this project is still running. Try again when it has finished.",
    ),
    (409, "GitHub repository is required"): (
        "GITHUB_REPO_REQUIRED",
        "Enter an existing GitHub repository URL.",
    ),
    (400, "GitHub repository URL is invalid"): (
        "GITHUB_REPO_INVALID",
        "Enter a GitHub repository URL such as https://github.com/owner/repo.",
    ),
    (409, "GitHub repository does not match project"): (
        "GITHUB_REPO_MISMATCH",
        "This project is already linked to a different repository.",
    ),
    (404, "GitHub repository branches are unavailable"): (
        "GITHUB_BRANCHES_UNAVAILABLE",
        "Check that the repository exists and your GitHub account can read its branches.",
    ),
    (400, "GitHub branch selection is required"): (
        "GITHUB_BRANCH_REQUIRED",
        "Open the push page and select a GitHub branch first.",
    ),
    (400, "GitHub branch name is invalid"): (
        "GITHUB_BRANCH_INVALID",
        "Enter a valid GitHub branch name.",
    ),
    (404, "GitHub branch not found"): (
        "GITHUB_BRANCH_NOT_FOUND",
        "Check that the target or base branch exists in the linked GitHub repository.",
    ),
    (409, "GitHub branch already exists"): (
        "GITHUB_BRANCH_EXISTS",
        "That branch already exists. Choose it as an existing branch or enter a different name.",
    ),
    (409, "GitHub write access is missing"): (
        "GITHUB_WRITE_ACCESS_MISSING",
        "Your GitHub account can read this repository but not change it.",
    ),
    (409, "GitHub branch creation rejected"): (
        "GITHUB_BRANCH_CREATE_REJECTED",
        "GitHub rejected branch creation. Check repository permissions and branch rules.",
    ),
    (409, "GitHub branch update rejected"): (
        "GITHUB_BRANCH_UPDATE_REJECTED",
        "GitHub rejected the branch update. Check the branch permissions and try again.",
    ),
    (400, "Image tag is invalid"): (
        "IMAGE_TAG_INVALID",
        "Enter an image tag such as a commit SHA.",
    ),
    (404, "No deployable manifests found"): (
        "GITOPS_MANIFESTS_NOT_FOUND",
        "Push the generated Kubernetes files to the repository first.",
    ),
}

DEPLOYMENT_ERRORS = {
    (409, "Register an isolated GitOps application first"): (
        "GITOPS_REGISTRATION_REQUIRED",
        "Register this project on the GitOps page first.",
    ),
    (409, "No stable reviewed Git revision is available to deploy"): (
        "GITOPS_NOT_READY",
        "Argo CD is not ready for this project. Check its status on the GitOps page.",
    ),
    (409, "Application is unavailable, unsupported, or reconciling"): (
        "GITOPS_NOT_READY",
        "Argo CD is not ready for this project. Check its status on the GitOps page.",
    ),
    (409, "Repository is shared by another registered application"): (
        "GITOPS_REPOSITORY_SHARED",
        "Another registered application deploys from this repository.",
    ),
    (409, "GitHub access, branch, or repository prerequisite not satisfied"): (
        "GITHUB_ACCESS_REJECTED",
        "GitHub refused the request. Check your repository access and branch rules.",
    ),
    (409, "Repository has no deployment branch"): (
        "GITHUB_DEPLOYMENT_BRANCH_MISSING",
        f"OpsForge deploys the branch {settings.GITHUB_DEFAULT_BRANCH}, which this repository does not have.",
    ),
    (409, "Application is still registered"): (
        "APPLICATION_REGISTERED",
        "The application is still registered with Argo CD and would keep running. An administrator has to remove it there first.",
    ),
    (409, "Git state changed; request a new action"): (
        "GIT_STATE_CHANGED",
        "The repository changed in the meantime. Reload and try again.",
    ),
    (409, "Git already declares this state"): (
        "GIT_STATE_UNCHANGED",
        "Git already has this value, so there is nothing to change.",
    ),
    (409, "Deployment not found in the tracked manifests"): (
        "WORKLOAD_NOT_IN_GIT",
        "That deployment is not in the k8s/ folder of the linked repository.",
    ),
    (409, "Replica count exceeds the autoscaler maximum"): (
        "AUTOSCALER_LIMIT",
        "The autoscaler allows fewer replicas. Raise its maximum in Git first.",
    ),
    (409, "Manifests need a manual change in GitHub"): (
        "MANIFEST_UNSUPPORTED",
        "OpsForge cannot edit these manifests safely. Change them in GitHub.",
    ),
    (409, "The linked repository changed"): (
        "GITHUB_REPO_CHANGED",
        "This project is now linked to another repository. Check the pull request on GitHub.",
    ),
}
REGISTRATION_REQUIRED = DEPLOYMENT_ERRORS[
    (409, "Register an isolated GitOps application first")
]
GIT_STATE_CHANGED = DEPLOYMENT_ERRORS[(409, "Git state changed; request a new action")]
ALREADY_HANDLED = (
    "ACTION_ALREADY_HANDLED",
    "This action was already handled. Reload the page to see the result.",
)
HEALING_ERRORS = {
    (409, "A registered isolated application is required"): REGISTRATION_REQUIRED,
    (409, "Project does not have an isolated deployment target"): REGISTRATION_REQUIRED,
    (409, "Project namespace has not been provisioned"): REGISTRATION_REQUIRED,
    (409, "Deployment source changed; preview rollback again"): GIT_STATE_CHANGED,
    (409, "Deployment branch changed; preview rollback again"): GIT_STATE_CHANGED,
    (409, "Only requested actions may be approved"): ALREADY_HANDLED,
    (409, "Action is no longer eligible for execution"): ALREADY_HANDLED,
    (409, "Action already claimed"): ALREADY_HANDLED,
    (409, "Only open actions may be declined or cancelled"): ALREADY_HANDLED,
    (403, "Production workload remediation requires ADMIN approval"): (
        "APPROVAL_REQUIRED",
        "An administrator must approve this production change first.",
    ),
    (409, "Healing request is incomplete"): (
        "HEALING_REQUEST_INCOMPLETE",
        "This older request lacks details that are needed now. Create a new one.",
    ),
    (409, "No deployment matches this incident"): (
        "INCIDENT_TARGET_UNKNOWN",
        "This incident does not name a deployment. Request the restart on the Healing Actions page.",
    ),
    (409, "No earlier synced revision is available"): (
        "ROLLBACK_UNAVAILABLE",
        "Argo CD has not recorded an earlier version to restore.",
    ),
    (503, "GitOps rollback is awaiting platform approval"): (
        "ROLLBACK_DISABLED",
        "Rollback is not enabled on this platform yet.",
    ),
    (404, "Pod not found"): (
        "POD_NOT_FOUND",
        "That pod no longer exists. Reload the page.",
    ),
    (409, "Pod cannot be restarted"): (
        "POD_WITHOUT_DEPLOYMENT",
        "This pod does not belong to a deployment, so it cannot be restarted here.",
    ),
    (409, "Deployment is not running"): (
        "DEPLOYMENT_NOT_RUNNING",
        "That deployment is not running in the project namespace.",
    ),
}
SCAN_ERRORS = {
    (503, "Scanner unavailable"): (
        "SCANNER_UNAVAILABLE",
        "Security scans are not available on this server.",
    ),
    (429, "Another security scan is running"): (
        "SCAN_RUNNING",
        "Another scan is running. Try again when it has finished.",
    ),
    (409, "Security scanning is disabled for this project"): (
        "SCAN_DISABLED",
        "Security scans are switched off for this project.",
    ),
    (409, "Generate a supported set of deployment files first"): (
        "SCAN_FILES_REQUIRED",
        "Generate deployment files for this project first.",
    ),
    (409, "Link a GitHub repository for source scanning"): (
        "SCAN_SOURCE_REQUIRED",
        "Link a GitHub repository to this project, or upload a ZIP of its code.",
    ),
}
ACCOUNT_ERRORS = {
    (400, "Password is too common"): (
        "PASSWORD_TOO_COMMON",
        "This password is one of those that are tried first. Choose another one.",
    ),
    (400, "Invalid or expired reset link"): (
        "RESET_LINK_INVALID",
        "This link was already used or has expired. Ask for a new one.",
    ),
    (400, "Current password is wrong"): (
        "WRONG_PASSWORD",
        "That is not your current password.",
    ),
    (400, "Admins cannot delete their own account"): (
        "ADMIN_ACCOUNT",
        "Admin accounts cannot be deleted here.",
    ),
}
UPLOAD_ERRORS = {
    (413, "File too large"): CODE_TOO_LARGE,
    (413, "Uncompressed ZIP payload is too large"): CODE_TOO_LARGE,
    (413, "GitHub repository archive is too large"): CODE_TOO_LARGE,
    (413, "ZIP contains too many entries"): TOO_MANY_FILES,
    (413, "ZIP central directory is too large"): TOO_MANY_FILES,
    (409, "Project limit reached"): (
        "PROJECT_LIMIT",
        "You have as many projects as one account can have. Delete one that you no longer need.",
    ),
    (429, "Another upload is running"): (
        "UPLOAD_BUSY",
        "Another upload is still being read. Try again in a moment.",
    ),
    (429, "Another analysis is running"): (
        "ANALYSIS_BUSY",
        "OpsForge is still reading another project. Try again in a minute.",
    ),
    (413, "The code is too large to read"): (
        "ANALYSIS_TOO_LARGE",
        "This code is too large to read. Leave out what is not source code.",
    ),
    (400, "ZIP is protected with a password"): (
        "ZIP_ENCRYPTED",
        "This ZIP is protected with a password. Create it again without one.",
    ),
}

FILE_ERRORS = {
    (409, "Project has no files yet"): (
        "NO_GENERATED_FILES",
        "Generate the files of this project first.",
    ),
}

GUEST_ERRORS = {
    (429, "Guest generation limit reached"): (
        "GUEST_LIMIT",
        "You have used all guest generations. Create an account or log in to go on.",
    ),
}

INCIDENT_ERRORS = {
    (409, "Incident limit reached"): (
        "INCIDENT_LIMIT",
        "Your projects have as many incidents as one account can have.",
    ),
}

OPSMIND_ERRORS = {
    (429, "OpsMind is busy"): (
        "OPSMIND_BUSY",
        "OpsMind is still answering other questions. Try again in a moment.",
    ),
}

PUBLIC_ERRORS = (
    GITHUB_PUSH_ERRORS
    | DEPLOYMENT_ERRORS
    | HEALING_ERRORS
    | SCAN_ERRORS
    | ACCOUNT_ERRORS
    | UPLOAD_ERRORS
    | OPSMIND_ERRORS
    | INCIDENT_ERRORS
    | GUEST_ERRORS
    | FILE_ERRORS
)


def status_error(status: int) -> JSONResponse:
    code, message = ERRORS.get(status, ("HTTP_ERROR", "Request could not be completed"))
    return error_response(message, code, status)


def unexpected_error(exc: Exception) -> JSONResponse:
    log_failure("Unhandled request error", exc)
    return status_error(500)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code >= 500:
            log_failure("Request failed", exc.__cause__ or exc)
        if exc.status_code == 403 and exc.detail == "Email verification required":
            response = error_response(
                "Email verification required", "EMAIL_VERIFICATION_REQUIRED", 403
            )
        elif exc.status_code == 409 and exc.detail == "Connect GitHub to continue":
            response = error_response(
                "Connect GitHub to continue", "GITHUB_CONNECTION_REQUIRED", 409
            )
        elif isinstance(exc.detail, str) and (
            public := PUBLIC_ERRORS.get((exc.status_code, exc.detail))
        ):
            response = error_response(public[1], public[0], exc.status_code)
        else:
            response = status_error(exc.status_code)
        for name, value in (exc.headers or {}).items():
            if name.lower() in {"www-authenticate", "allow", "retry-after"}:
                response.headers[name] = value
        if exc.status_code == 401:
            response.headers.setdefault("WWW-Authenticate", "Bearer")
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return status_error(422)

    @app.exception_handler(NoTemplateError)
    async def no_template(_: Request, exc: NoTemplateError) -> JSONResponse:
        return error_response(str(exc), "STACK_NOT_SUPPORTED", 409)

    @app.exception_handler(DBAPIError)
    async def database_error(_: Request, exc: DBAPIError) -> JSONResponse:
        log_failure("Database operation failed", exc)
        state = (
            getattr(exc.orig, "pgcode", None)
            or getattr(exc.orig, "sqlstate", None)
            or ""
        )
        if state == "23505":
            return status_error(409)
        if state == TOO_LONG_FOR_ITS_COLUMN:
            return status_error(422)
        if exc.connection_invalidated or state.startswith("08"):
            return status_error(503)
        return status_error(500)

    @app.exception_handler(RequestError)
    async def upstream_error(_: Request, exc: RequestError) -> JSONResponse:
        log_failure("Upstream request failed", exc)
        return status_error(504 if isinstance(exc, TimeoutException) else 502)

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception) -> JSONResponse:
        return unexpected_error(exc)
