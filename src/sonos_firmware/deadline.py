"""Cooperative four-hour wind-down, not an operation timeout.

The workflow owns the four-hour clock. Workers start no new work units once
it passes, but never cancel, shorten, or time out a unit already underway.
No clock is imposed outside a workflow that explicitly sets the timestamp.
"""
import os
import time
from contextvars import ContextVar


_stop = ContextVar('work_stop', default=None)


def run_cooperatively(stop, fn, *args):
    """Stop starting background requests if the owning worker fails."""
    token = _stop.set(stop)
    try:
        return fn(*args)
    finally:
        _stop.reset(token)


def remaining():
    """Seconds until the workflow begins winding down, or None without a clock."""
    value = os.environ.get("SONOS_WIND_DOWN_AT")
    return max(0.0, float(value) - time.time()) if value is not None else None


def winding_down():
    """Whether another work unit should be deferred until the next workflow."""
    stop = _stop.get()
    left = remaining()
    return (stop is not None and stop.is_set()) or (left is not None and left <= 0)
