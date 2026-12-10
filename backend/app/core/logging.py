import logging
import traceback
from contextvars import ContextVar
from types import TracebackType

request_id: ContextVar[str] = ContextVar("request_id", default="-")


def _frames(tb: TracebackType | None) -> str:
    return " <- ".join(
        f"{frame.f_code.co_filename}:{line} ({frame.f_code.co_name})"
        for frame, line in traceback.walk_tb(tb)
    )


def log_failure(operation: str, exc: BaseException) -> None:
    """Record the failing code path without serializing exception values or locals."""
    logging.getLogger("opsforge.errors").warning(
        "%s request_id=%s error=%s frames=%s",
        operation,
        request_id.get(),
        type(exc).__name__,
        _frames(exc.__traceback__),
    )


class SafeAccessLog(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) == 5:
            client, method, path, protocol, status = record.args
            record.args = (
                client,
                method,
                str(path).partition("?")[0],
                protocol,
                status,
            )
        return True


class SafeServerErrorLog(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if record.exc_info and record.exc_info[0]:
            error_type, _, tb = record.exc_info
            record.msg = "ASGI server error request_id=%s error=%s frames=%s"
            record.args = (request_id.get(), error_type.__name__, _frames(tb))
            record.exc_info = None
            record.exc_text = None
        elif "Traceback (most recent call last)" in record.getMessage():
            # Starlette sends preformatted lifespan tracebacks to Uvicorn.
            record.msg = "Application lifespan failed"
            record.args = ()
            record.exc_text = None
        return True


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s"
    )
    access_logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, SafeAccessLog) for item in access_logger.filters):
        access_logger.addFilter(SafeAccessLog())
    error_logger = logging.getLogger("uvicorn.error")
    if not any(isinstance(item, SafeServerErrorLog) for item in error_logger.filters):
        error_logger.addFilter(SafeServerErrorLog())
    logging.getLogger("httpx").setLevel(logging.WARNING)
