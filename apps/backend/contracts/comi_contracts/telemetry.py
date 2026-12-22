"""Errors the web app reports from the browser."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ClientErrorIn(BaseModel):
    kind: Literal["render", "script", "promise"]
    message: str = Field(min_length=1, max_length=500)
    stack: str | None = Field(default=None, max_length=6000)
    # Path only: query strings can hold invite and verification tokens.
    path: str = Field(max_length=300)
    # Next.js ID that matches a server-side rendering error in the site's logs.
    digest: str | None = Field(default=None, max_length=100)
