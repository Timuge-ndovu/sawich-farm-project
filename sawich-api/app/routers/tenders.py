import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import Pagination, admin_only, customer_only, page_of, paginate
from app.core.errors import not_found
from app.models import ApplicationStatus, Tender, TenderApplication, TenderStatus, User, utcnow
from app.schemas import (
    ApplicationApproveIn, ApplicationApproveOut, ApplicationIn, ApplicationOut, OrderOut, Page, ReasonIn,
    TenderCreate, TenderOut, TenderUpdate,
)
from app.services import tender_service as svc
from app.services.common import run_tx

router = APIRouter(tags=["Tenders"])


def _tender(t) -> dict:
    return TenderOut.model_validate(t).model_dump(mode="json")


def _application(a) -> dict:
    return ApplicationOut.model_validate(a).model_dump(mode="json")


@router.get("/tenders", response_model=Page[TenderOut])
def list_open_tenders(pg: Pagination = Depends(), db: Session = Depends(get_db)):
    query = (select(Tender).where(Tender.status == TenderStatus.OPEN, Tender.closing_date > utcnow())
             .order_by(Tender.closing_date))
    items, total = paginate(db, query, pg)
    return page_of(items, total, pg, TenderOut)


@router.get("/admin/tenders", response_model=Page[TenderOut])
def admin_list_tenders(status: TenderStatus | None = None, pg: Pagination = Depends(),
                       admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    query = select(Tender).order_by(Tender.created_at.desc())
    if status:
        query = query.where(Tender.status == status)
    items, total = paginate(db, query, pg)
    return page_of(items, total, pg, TenderOut)


# static path must be declared before /tenders/{tender_id}
@router.get("/tenders/applications/mine", response_model=Page[ApplicationOut])
def my_applications(pg: Pagination = Depends(), user: User = Depends(customer_only), db: Session = Depends(get_db)):
    query = select(TenderApplication).where(TenderApplication.customer_id == user.id).order_by(TenderApplication.created_at.desc())
    items, total = paginate(db, query, pg)
    return page_of(items, total, pg, ApplicationOut)


@router.get("/tenders/{tender_id}", response_model=TenderOut)
def get_tender(tender_id: uuid.UUID, db: Session = Depends(get_db)):
    t = db.get(Tender, tender_id)
    if t is None or t.status == TenderStatus.DRAFT:
        raise not_found("Tender")
    return t


@router.post("/tenders", response_model=TenderOut, status_code=status.HTTP_201_CREATED)
def create_tender(data: TenderCreate, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return run_tx(db, lambda: svc.create_tender(db, admin, data, data.publish), _tender)


@router.put("/tenders/{tender_id}", response_model=TenderOut)
def update_tender(tender_id: uuid.UUID, data: TenderUpdate, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return run_tx(db, lambda: svc.update_tender(db, admin, tender_id, data, data.publish), _tender)


@router.post("/tenders/{tender_id}/close", response_model=TenderOut)
def close_tender(tender_id: uuid.UUID, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return run_tx(db, lambda: svc.close_tender(db, admin, tender_id), _tender)


@router.post("/tenders/{tender_id}/applications", response_model=ApplicationOut, status_code=status.HTTP_201_CREATED)
def apply(tender_id: uuid.UUID, data: ApplicationIn, user: User = Depends(customer_only), db: Session = Depends(get_db)):
    return run_tx(db, lambda: svc.apply(db, user, tender_id, data), _application)


@router.get("/tenders/{tender_id}/applications", response_model=Page[ApplicationOut])
def tender_applications(tender_id: uuid.UUID, status: ApplicationStatus | None = None, pg: Pagination = Depends(),
                        admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    query = select(TenderApplication).where(TenderApplication.tender_id == tender_id).order_by(TenderApplication.quoted_unit_price)
    if status:
        query = query.where(TenderApplication.status == status)
    items, total = paginate(db, query, pg)
    return page_of(items, total, pg, ApplicationOut)


@router.post("/tender-applications/{application_id}/approve", response_model=ApplicationApproveOut)
def approve_application(application_id: uuid.UUID, data: ApplicationApproveIn | None = None,
                        admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    data = data or ApplicationApproveIn()

    def ser(result) -> dict:
        app_, order = result
        return {"application": _application(app_), "order": OrderOut.model_validate(order).model_dump(mode="json")}

    return run_tx(db, lambda: svc.approve_application(db, admin, application_id, data.worker_id), ser)


@router.post("/tender-applications/{application_id}/reject", response_model=ApplicationOut)
def reject_application(application_id: uuid.UUID, data: ReasonIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return run_tx(db, lambda: svc.reject_application(db, admin, application_id, data.reason), _application)
