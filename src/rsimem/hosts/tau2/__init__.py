"""Hermes-as-host integration for tau2-Bench."""

from __future__ import annotations

from .tool_port import (
    DEFAULT_TOOLSET,
    Tau2ToolPortError,
    forward_tool_call,
    register_tau2_toolset,
)

__all__ = [
    "DEFAULT_TOOLSET",
    "Tau2ToolPortError",
    "forward_tool_call",
    "register_tau2_toolset",
]
