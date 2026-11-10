"""Shared base for all Tailrd models."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class TailrdModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)
