import json
import logging
import os

from dotenv import load_dotenv
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.connection import SessionLocal


load_dotenv()

logger = logging.getLogger(__name__)

REDIS_URL = os.getenv(
    "REDIS_URL",
    "redis://localhost:6379/0",
)

REDIS_STREAM = os.getenv(
    "REDIS_STREAM",
    "booking_events",
)


# Configure Redis connection
redis_client = Redis.from_url(
    REDIS_URL,
    decode_responses=True,
    socket_connect_timeout=2,
    socket_timeout=2,
)


# Publish one unpublished outbox event
def publish_next_event(db: Session):

    with db.begin():

        event = db.execute(
            text("""
                SELECT *
                FROM outbox_events
                WHERE published = FALSE
                ORDER BY created_at
                LIMIT 1
                FOR UPDATE SKIP LOCKED
            """)
        ).mappings().first()

        if event is None:
            return False

        event_message_id = event["event_message_id"]

        try:
            payload = event["payload"]

            if isinstance(payload, str):
                payload = json.loads(payload)

            redis_client.xadd(
                REDIS_STREAM,
                {
                    "payload": json.dumps(payload)
                },
            )

        except RedisError as exc:

            db.execute(
                text("""
                    UPDATE outbox_events
                    SET attempts = attempts + 1
                    WHERE event_message_id = :event_message_id
                """),
                {
                    "event_message_id": event_message_id
                },
            )

            logger.warning(
                "Failed to publish event %s: %s",
                event_message_id,
                exc,
            )

            return False

        # Mark the event as published
        db.execute(
            text("""
                UPDATE outbox_events
                SET published = TRUE,
                    published_at = NOW(),
                    attempts = attempts + 1
                WHERE event_message_id = :event_message_id
            """),
            {
                "event_message_id": event_message_id
            },
        )

        logger.info(
            "Published booking event %s",
            event_message_id,
        )

        return True


# Publish a batch of pending events
def publish_pending_events(batch_size: int = 20):

    published_count = 0

    with SessionLocal() as db:

        for _ in range(batch_size):

            if not publish_next_event(db):
                break

            published_count += 1

    return published_count