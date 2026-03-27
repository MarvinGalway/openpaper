"""No-op telemetry stub. PostHog removed for desktop mode."""


def track_event(event_name: str, properties=None, user_id=None, sync=False) -> None:
    pass
