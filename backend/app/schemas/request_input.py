"""What a request may contain. Everything else ends before the database is asked."""

from typing import Annotated

from pydantic import BaseModel, Field, field_validator

NUL = "\0"
# For single values of a form or an address, which have no model.
NO_NUL = r"^[^\x00]*$"

# As long as the description on the page for new projects.
Description = Annotated[str, Field(max_length=8_000)]
LongText = Annotated[str, Field(max_length=20_000)]
# These are as long as their columns.
ShortText = Annotated[str, Field(max_length=255)]
BranchName = Annotated[str, Field(max_length=255)]
Address = Annotated[str, Field(max_length=500)]
FilePaths = Annotated[
    list[Annotated[str, Field(max_length=500)]], Field(max_length=1_000)
]
# Kubernetes has no longer names.
ResourceName = Annotated[str, Field(max_length=253, pattern=NO_NUL)]
SearchText = Annotated[str, Field(max_length=500, pattern=NO_NUL)]
# Tokens of GitHub, Kubernetes and this server are far shorter.
Secret = Annotated[str, Field(max_length=8_000)]


def _has_nul(value: object) -> bool:
    if isinstance(value, str):
        return NUL in value
    if isinstance(value, dict):
        return any(_has_nul(part) for pair in value.items() for part in pair)
    return isinstance(value, list) and any(map(_has_nul, value))


class RequestInput(BaseModel):
    """PostgreSQL and the password check have no answer for the character NUL."""

    @field_validator("*")
    @classmethod
    def without_nul(cls, value: object) -> object:
        if _has_nul(value):
            raise ValueError("The character NUL is not allowed")
        return value
