"""Validation helpers for scheduled transmission restart cycles."""

from __future__ import annotations

AUTO_CYCLE_MINUTES_DEFAULT = 10
AUTO_CYCLE_MINUTES_MIN = 1
AUTO_CYCLE_MINUTES_MAX = 1_440


def auto_cycle_delay_ms(value: str | int) -> int:
    """Return a validated restart interval in milliseconds."""
    if isinstance(value, bool):
        raise ValueError("Automatic restart interval must be a whole number of minutes.")

    try:
        minutes = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "Automatic restart interval must be a whole number of minutes."
        ) from exc

    if not AUTO_CYCLE_MINUTES_MIN <= minutes <= AUTO_CYCLE_MINUTES_MAX:
        raise ValueError(
            "Automatic restart interval must be between "
            f"{AUTO_CYCLE_MINUTES_MIN} and {AUTO_CYCLE_MINUTES_MAX} minutes."
        )

    return minutes * 60_000
