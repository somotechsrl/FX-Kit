"""Shared stop-fade settings and envelope for the looper and drum transport."""
import math
import time

DEFAULT_SECONDS = 2.0
MAX_SECONDS = 10.0


def fade_seconds(value):
    try:
        value = float(value)
        if math.isfinite(value):return max(0., min(MAX_SECONDS, value))
    except (TypeError, ValueError):
        pass
    return DEFAULT_SECONDS


class StopFade:
    def __init__(self, seconds, started=None):
        self.seconds = fade_seconds(seconds)
        self.started = time.monotonic() if started is None else started

    def gain(self, now=None):
        now = time.monotonic() if now is None else now
        return max(0., 1.-max(0., now-self.started)/self.seconds) if self.seconds else 0.
