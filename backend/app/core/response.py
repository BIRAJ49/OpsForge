from typing import Any

from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse


def success_response(
    message: str, data: Any = None, status_code: int = 200
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=jsonable_encoder(
            {
                "success": True,
                "message": message,
                "data": data if data is not None else {},
            }
        ),
    )


def error_response(
    message: str, error_code: str, status_code: int = 400, data: dict | None = None
) -> JSONResponse:
    """With `data`, the page can say more than the code alone. It is public as well."""
    content = {"success": False, "message": message, "error_code": error_code}
    return JSONResponse(
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
        content=content if data is None else {**content, "data": data},
    )
