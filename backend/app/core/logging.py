import logging
import traceback
from contextvars import ContextVar

request_id: ContextVar[str] = ContextVar("request_id", default="-")


def log_failure(operation: str, exc: BaseException) -> None:
    """Record the failing code path without serializing exception values or locals."""
    trace = traceback.extract_tb(exc.__traceback__)
    frames = " <- ".join(f"{frame.filename}:{frame.lineno} ({frame.name})" for frame in trace)
    logging.getLogger("opsforge.errors").warning(
        "%s request_id=%s error=%s frames=%s", operation, request_id.get(), type(exc).__name__, frames
    )


class SafeAccessLog(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) == 5:
            client, method, path, protocol, status = record.args
            record.args = (client, method, str(path).partition("?")[0], protocol, status)
        return True


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    access_logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, SafeAccessLog) for item in access_logger.filters):
        access_logger.addFilter(SafeAccessLog())
    logging.getLogger("httpx").setLevel(logging.WARNING)
