from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from notification_service.schemas import NotificationCreate


class NotificationNotFoundError(Exception):
    pass


# Store a notification without creating duplicates
def create_notification(
    db: Session,
    notification: NotificationCreate,
):
    with db.begin():

        parameters = notification.model_dump()
        parameters["id"] = uuid4()

        result = db.execute(
            text("""
                INSERT INTO notifications (
                    id,
                    event_message_id,
                    booking_id,
                    event_id,
                    user_id,
                    message
                )
                VALUES (
                    :id,
                    :event_message_id,
                    :booking_id,
                    :event_id,
                    :user_id,
                    :message
                )
                ON CONFLICT (event_message_id) DO NOTHING
                RETURNING *
            """),
            parameters,
        ).mappings().first()

        if result is not None:
            return dict(result), True

        # Retrieve the existing notification
        existing = db.execute(
            text("""
                SELECT *
                FROM notifications
                WHERE event_message_id = :event_message_id
            """),
            {
                "event_message_id":
                    notification.event_message_id
            },
        ).mappings().one()

        return dict(existing), False


# Get all notifications
def get_all_notifications(db: Session):

    with db.begin():

        result = db.execute(
            text("""
                SELECT *
                FROM notifications
                ORDER BY created_at DESC
            """)
        ).mappings().all()

        return [dict(row) for row in result]


# Get a notification by ID
def get_notification(
    db: Session,
    notification_id: UUID,
):
    with db.begin():

        result = db.execute(
            text("""
                SELECT *
                FROM notifications
                WHERE id = :notification_id
            """),
            {"notification_id": notification_id},
        ).mappings().first()

        if result is None:
            raise NotificationNotFoundError(
                "Notification not found"
            )

        return dict(result)


# Get notifications belonging to a user
def get_user_notifications(
    db: Session,
    user_id: int,
):
    with db.begin():

        result = db.execute(
            text("""
                SELECT *
                FROM notifications
                WHERE user_id = :user_id
                ORDER BY created_at DESC
            """),
            {"user_id": user_id},
        ).mappings().all()

        return [dict(row) for row in result]