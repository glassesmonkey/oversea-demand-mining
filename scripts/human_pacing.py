#!/usr/bin/env python3
"""Single-tab pacing shared by Similarweb UI collectors."""

from __future__ import annotations

import random
import time
from collections.abc import Callable


DEFAULT_MIN_DELAY_SECONDS = 35.0
DEFAULT_MAX_DELAY_SECONDS = 55.0


def validate_delay_range(minimum: float, maximum: float) -> None:
    if minimum < 0 or maximum < minimum or maximum > 60:
        raise ValueError("human delay must satisfy 0 <= minimum <= maximum <= 60")


def human_pause(
    minimum: float,
    maximum: float,
    *,
    random_fn: Callable[[float, float], float] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> float:
    validate_delay_range(minimum, maximum)
    chooser = random_fn or random.uniform
    sleeper = sleep_fn or time.sleep
    delay = round(float(chooser(minimum, maximum)), 3)
    sleeper(delay)
    return delay
