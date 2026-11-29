"""Схемы Editor."""
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class EditorInput(BaseModel):
    """Черновик поста и исходная статья для проверки."""

    headline: str
    body: str
    article_text: str
    source: str
    category: str
    reason: str


class EditorOutput(BaseModel):
    """Вердикт редактора."""

    verdict: Literal["approve", "rewrite"]
    issues: list[str] = Field(default_factory=list)
    feedback: str = ""

    @model_validator(mode="after")
    def check_consistency(self) -> "EditorOutput":
        if self.verdict == "approve" and (self.issues or self.feedback):
            raise ValueError("approve must have empty issues and feedback")
        if self.verdict == "rewrite" and not self.issues:
            raise ValueError("rewrite must have at least one issue")
        if self.verdict == "rewrite" and not self.feedback.strip():
            raise ValueError("rewrite must have feedback")
        return self
