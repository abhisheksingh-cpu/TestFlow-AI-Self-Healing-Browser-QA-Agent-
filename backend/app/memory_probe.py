"""Log container memory use, tagged by run phase, to find which phase spikes."""

import logging

log = logging.getLogger("app.memory")


def log_memory(phase: str, **details: object) -> float | None:
    """Log cgroup working-set usage. Monitoring must never interrupt a run."""
    try:
        from app.runner import _container_memory_usage_percent

        percent = _container_memory_usage_percent()
    except Exception:
        return None

    extra = " ".join(f"{key}={value}" for key, value in details.items())
    used = "unknown" if percent is None else f"{percent:.1f}%"
    log.info("memory phase=%s used=%s %s", phase, used, extra)
    return percent
