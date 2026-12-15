import logging
import os
import socket
from uuid import uuid4

from dotenv import load_dotenv
from pydantic import ValidationError
from redis import Redis
from redis.exceptions import ResponseError

from database.connection import SessionLocal
from notification_service import repository
from notification_service.schemas import (
    BookingConfirmedEvent,
    NotificationCreate,
)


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

CONSUMER_GROUP = os.getenv(
    "REDIS_CONSUMER_GROUP",
    "notification_workers",
)

CONSUMER_NAME = (
    f"{socket.gethostname()}-{uuid4().hex[:8]}"
)

DEAD_LETTER_STREAM = f"{REDIS_STREAM}_dead_letter"


# Configure Redis connection
redis_client = Redis.from_url(
    REDIS_URL,
    decode_responses=True,
    socket_connect_timeout=2,
    socket_timeout=5,
)


# Create the consumer group if it does not exist
def ensure_consumer_group():

    try:
        redis_client.xgroup_create(
            name=REDIS_STREAM,
            groupname=CONSUMER_GROUP,
            id="0",
            mkstream=True,
        )

        logger.info("Consumer group created")

    except ResponseError as exc:

        if "BUSYGROUP" not in str(exc):
            raise


# Process a single booking event
def process_message(message_id, fields):

    try:
        event = BookingConfirmedEvent.model_validate_json(
            fields["payload"]
        )

    except (ValidationError, KeyError) as exc:

        logger.warning(
            "Invalid booking event %s: %s",
            message_id,
            exc,
        )

        # Preserve invalid messages for inspection
        redis_client.xadd(
            DEAD_LETTER_STREAM,
            {
                "original_message_id": message_id,
                "payload": fields.get("payload", ""),
                "error": str(exc),
            },
        )

        redis_client.xack(
            REDIS_STREAM,
            CONSUMER_GROUP,
            message_id,
        )

        return False

    notification = NotificationCreate(
        event_message_id=event.event_message_id,
        booking_id=event.booking_id,
        event_id=event.event_id,
        user_id=event.user_id,
        message="Your ticket booking has been confirmed.",
    )

    # Store notification in PostgreSQL
    with SessionLocal() as db:

        stored_notification, created = (
            repository.create_notification(
                db,
                notification,
            )
        )

    # Acknowledge only after successful database commit
    redis_client.xack(
        REDIS_STREAM,
        CONSUMER_GROUP,
        message_id,
    )

    if created:
        logger.info(
            "Notification created for booking %s",
            event.booking_id,
        )

    else:
        logger.info(
            "Duplicate event ignored: %s",
            event.event_message_id,
        )

    return True


# Read and process new messages
def consume_new_messages(batch_size: int = 10):

    ensure_consumer_group()

    messages = redis_client.xreadgroup(
        groupname=CONSUMER_GROUP,
        consumername=CONSUMER_NAME,
        streams={REDIS_STREAM: ">"},
        count=batch_size,
        block=1000,
    )

    processed_count = 0

    for stream_name, entries in messages:

        for message_id, fields in entries:

            try:
                if process_message(message_id, fields):
                    processed_count += 1

            except Exception:

                logger.exception(
                    "Failed to process message %s",
                    message_id,
                )

    return processed_count
    
# Minimum idle time before recovering a message
MIN_IDLE_TIME = 30000

# Track the current recovery scan position
recovery_cursor = "0-0"


# Recover pending messages
def recover_pending_messages(batch_size: int = 10):

    global recovery_cursor

    ensure_consumer_group()

    result = redis_client.xautoclaim(
        name=REDIS_STREAM,
        groupname=CONSUMER_GROUP,
        consumername=CONSUMER_NAME,
        min_idle_time=MIN_IDLE_TIME,
        start_id=recovery_cursor,
        count=batch_size,
    )

    # Continue from the next scan position
    recovery_cursor = result[0]

    messages = result[1]

    processed_count = 0

    for message_id, fields in messages:

        try:
            if process_message(message_id, fields):
                processed_count += 1

                logger.info(
                    "Recovered pending message %s",
                    message_id,
                )

        except Exception:

            logger.exception(
                "Failed to recover message %s",
                message_id,
            )

    return processed_count