"""Build deterministic add-one and leave-one-out feedback-channel arms."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Iterable

from rsimem.memory.feedback_channels import FEEDBACK_CHANNELS


def _canonical_channels(channels: Iterable[str]) -> tuple[str, ...]:
    selected = tuple(sorted(set(channels)))
    unknown = set(selected) - FEEDBACK_CHANNELS
    if unknown:
        raise ValueError(f"unknown feedback channel(s): {sorted(unknown)}")
    return selected


def build_feedback_channel_matrix(
    *, channels: Iterable[str] = FEEDBACK_CHANNELS,
) -> dict[str, object]:
    """Return stable arm identities without executing a provider run."""

    full = _canonical_channels(channels)
    empty: tuple[str, ...] = ()

    def arm(kind: str, selected: Iterable[str], omitted: str | None = None) -> dict[str, object]:
        canonical = _canonical_channels(selected)
        arm_id = f"{kind}-" + ("none" if not canonical else "+".join(canonical))
        return {
            "arm_id": arm_id,
            "kind": kind,
            "channels": list(canonical),
            "omitted_channel": omitted,
        }

    add_one = [arm("add_one", (channel,)) for channel in full]
    leave_one_out = [
        arm("leave_one_out", (channel for channel in full if channel != omitted), omitted)
        for omitted in full
    ]
    return {
        "schema": "rsimem-feedback-channel-matrix-v1",
        "full_channels": list(full),
        "add_one": add_one,
        "leave_one_out": leave_one_out,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channels", default=",".join(sorted(FEEDBACK_CHANNELS)))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    selected = (item.strip() for item in args.channels.split(",") if item.strip())
    payload = build_feedback_channel_matrix(channels=selected)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=True, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"add_one": len(payload["add_one"]), "leave_one_out": len(payload["leave_one_out"])}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["build_feedback_channel_matrix"]
