from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import Pagination, current_user, page_of, paginate
from app.core.errors import not_found
from app.models import Notification, User
from app.schemas import NotificationOut

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get("")
def list_notifications(unread_only: bool = False, pg: Pagination = Depends(), user: User = Depends(current_user),
                       db: Session = Depends(get_db)):
    query = select(Notification).where(Notification.user_id == user.id).order_by(Notification.created_at.desc(), Notification.id.desc())
    if unread_only:
        query = query.where(Notification.is_read.is_(False))
    items, total = paginate(db, query, pg)
    unread = db.execute(select(func.count(Notification.id)).where(Notification.user_id == user.id,
                                                                  Notification.is_read.is_(False))).scalar_one()
    return {**page_of(items, total, pg, NotificationOut), "unread_count": unread}


@router.post("/read-all", status_code=204)
def read_all(user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.execute(update(Notification).where(Notification.user_id == user.id, Notification.is_read.is_(False)).values(is_read=True))
    db.commit()
    return Response(status_code=204)


@router.patch("/{notification_id}/read", response_model=NotificationOut)
def mark_read(notification_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    n = db.get(Notification, notification_id)
    if n is None or n.user_id != user.id:
        raise not_found("Notification")
    n.is_read = True
    db.commit()
    return n
