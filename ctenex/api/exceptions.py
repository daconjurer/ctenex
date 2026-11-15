from typing import Any

from fastapi import HTTPException

# HTTP exceptions (meant to stop execution on the spot)


class CtenexException(HTTPException):
    def __init__(
        self,
        status_code: int,
        detail: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(status_code=status_code, detail=detail, headers=headers)
