import uuid
from typing import Literal

from pydantic import BaseModel


class DiscoveryAccepted(BaseModel):
    job_id: uuid.UUID


class DiscoveryCandidate(BaseModel):
    url: str
    page_type: Literal["pricing", "product", "changelog"]
    score: int
    reason: str


class DiscoveryOut(BaseModel):
    job_id: uuid.UUID
    status: Literal["queued", "completed", "failed"]
    reason: str | None = None
    candidates: list[DiscoveryCandidate]
