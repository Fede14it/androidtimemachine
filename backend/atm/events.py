"""Live events and rate limiting on Redis/Valkey.

Nothing durable is kept here: losing Redis loses live updates, never jobs or backups.
"""

import json
import logging
import uuid
from functools import lru_cache
from typing import Any

import redis

from atm.config import get_settings

log = logging.getLogger(__name__)
CHANNEL = "atm:events"


@lru_cache
def get_redis() -> redis.Redis:
    return redis.Redis.from_url(get_settings().redis_url, socket_timeout=2, socket_connect_timeout=2)


def publish(kind: str, *, user_id: uuid.UUID | None = None, **data: Any) -> None:
    """Send an event to a user's open dashboards. With no user, only administrators receive it."""
    message = {"kind": kind, "user_id": str(user_id) if user_id else None, "data": data}
    try:
        get_redis().publish(CHANNEL, json.dumps(message, default=str))
    except redis.RedisError as exc:
        log.warning("live event not delivered: %s", exc)


def too_many_attempts(bucket: str, limit: int, window_seconds: int = 60) -> bool:
    key = f"atm:rate:{bucket}"
    try:
        pipe = get_redis().pipeline()
        pipe.incr(key)
        pipe.expire(key, window_seconds, nx=True)
        count, _ = pipe.execute()
    except redis.RedisError as exc:
        # Refusing every login while Redis is down would lock the owner out during an incident.
        log.error("rate limiting unavailable: %s", exc)
        return False
    return int(count) > limit
