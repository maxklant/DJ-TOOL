"""Redis-streams queue layer for dj-tool workers.

Public API:
    EventPublisher       publish typed events
    EventConsumer        consumer-group reader with ack/claim helpers
    RetryScheduler       [1h, 6h, 24h] backoff per DOMAIN_RULES.md
    DeadLetterQueue      XPENDING/XCLAIM reclaim + permanent DLQ stream
    GearLever            system:gear-aware concurrency limiter
    events.*             Pydantic models for every EVENT_SCHEMAS.md event
"""

from shared.queue.consumer import EventConsumer, ParsedMessage
from shared.queue.dead_letter import DeadLetterQueue
from shared.queue.gear import (
    DEFAULT_GEAR,
    GEAR_CAPS,
    GEAR_KEY,
    GearLever,
    Lane,
)
from shared.queue.publisher import DEFAULT_MAXLEN, EventPublisher
from shared.queue.retry import (
    MAX_ATTEMPTS,
    RETRY_BACKOFF,
    RetryDecision,
    RetryScheduler,
)

__all__ = [
    "EventPublisher",
    "EventConsumer",
    "ParsedMessage",
    "DeadLetterQueue",
    "GearLever",
    "GEAR_CAPS",
    "GEAR_KEY",
    "DEFAULT_GEAR",
    "Lane",
    "RetryScheduler",
    "RetryDecision",
    "MAX_ATTEMPTS",
    "RETRY_BACKOFF",
    "DEFAULT_MAXLEN",
]
