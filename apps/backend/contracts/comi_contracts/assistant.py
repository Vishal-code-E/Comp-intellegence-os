"""The optional Analyze-page assistant: questions about the workspace's own
watches, checks and changes, answered by Claude through read-only tools."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from comi_contracts.analyze import AnalysisOut


class AssistantStatus(BaseModel):
    enabled: bool = Field(description="False when no model key is configured: the page is the analyzer only")


class AssistantTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=20_000)


class AssistantIn(BaseModel):
    """The conversation so far, oldest first. The browser keeps it; nothing is stored."""
    messages: list[AssistantTurn] = Field(min_length=1, max_length=40)

    @field_validator("messages")
    @classmethod
    def _ends_with_user(cls, v: list[AssistantTurn]) -> list[AssistantTurn]:
        if v[0].role != "user" or v[-1].role != "user":
            raise ValueError("the conversation must start and end with a user message")
        return v


class AssistantOut(BaseModel):
    reply: str = Field(description="Markdown: paragraphs, lists, bold, inline code and links to app pages")
    analyses: list[AnalysisOut] = Field(default_factory=list,
                                       description="Pricing analyses the assistant ran, for the plan cards")
    used_tools: list[str] = Field(default_factory=list)
