"""The conditions of a rule. The same in the browser: web/sdk/src/style/rules.ts; shared cases: tests/style_cases.json."""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal
from typing import Any

Value = str | bool | int | float | None


def plain(value: Any) -> Value:
    """A value from Arrow, pandas, NumPy or DuckDB as the browser sees it: moments in seconds since 1970, no NaN."""
    if hasattr(value, "item"):
        value = value.item()
    if value is None or isinstance(value, str | bool | int):
        return value
    if isinstance(value, dt.datetime):
        try:
            return value.timestamp() if value.tzinfo else value.replace(tzinfo=dt.UTC).timestamp()
        except ValueError:  # NaT of pandas
            return None
    if isinstance(value, dt.date):
        return dt.datetime.combine(value, dt.time(), dt.UTC).timestamp()
    if isinstance(value, float | Decimal):
        return float(value) if math.isfinite(value) else None
    return None


def matches(condition: Any, value: Value) -> bool:
    """Whether a flight with this ``value`` fulfils one condition. A missing value fulfils none."""
    if isinstance(condition, list):
        return any(matches(option, value) for option in condition)
    is_number = isinstance(value, int | float) and not isinstance(value, bool)
    if isinstance(condition, dict):
        return is_number and condition.get("min", -math.inf) <= value <= condition.get("max", math.inf)
    if isinstance(condition, str):
        return isinstance(value, str) and matches_text(condition, value)
    if isinstance(condition, bool):
        return isinstance(value, bool) and value == condition
    return is_number and value == condition


def matches_text(pattern: str, text: str) -> bool:
    """``*`` stands for any characters. Without a regular expression, as some patterns would take forever."""
    if "*" not in pattern:
        return text == pattern
    first, *middle, last = pattern.split("*")
    end = len(text) - len(last)
    if end < len(first) or not text.startswith(first) or not text.endswith(last):
        return False
    at = len(first)
    for part in middle:
        found = text.find(part, at, end)
        if found < 0:
            return False
        at = found + len(part)
    return True
