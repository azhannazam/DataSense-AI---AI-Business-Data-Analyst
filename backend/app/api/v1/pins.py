"""The dashboard of a dataset: pinned answers, private to the user who pinned them."""

from fastapi import APIRouter

from app.schemas import PinCreate, PinPatch
from app.security import CurrentUser, Db, OwnPin, VisibleDataset, own_question, require_ready
from app.services import pins

router = APIRouter()


@router.get("/datasets/{dataset_id}/pins")
def list_pins(dataset: VisibleDataset, user: CurrentUser, db: Db) -> dict:
    return {"items": pins.listing(db, user, dataset)}


@router.post("/datasets/{dataset_id}/pins", status_code=201)
def create_pin(body: PinCreate, dataset: VisibleDataset, user: CurrentUser, db: Db) -> dict:
    require_ready(dataset)
    out = pins.create(db, user, dataset, own_question(body.question_id, user, db), body.title)
    db.commit()
    return out


@router.patch("/pins/{pin_id}")
def update_pin(body: PinPatch, pin: OwnPin, db: Db) -> dict:
    pins.update(db, pin, body.title, body.position)
    db.commit()
    return {"id": pin.id, "title": pin.title, "position": pin.position}


@router.delete("/pins/{pin_id}", status_code=204)
def delete_pin(pin: OwnPin, db: Db) -> None:
    db.delete(pin)
    db.commit()


@router.post("/pins/{pin_id}/refresh")
def refresh_pin(pin: OwnPin, db: Db) -> dict:
    pin_id = pin.id
    db.rollback()  # a query may take seconds: do not keep the write lock
    return pins.refresh(pin_id)
