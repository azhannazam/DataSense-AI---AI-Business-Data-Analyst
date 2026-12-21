from typing import Annotated

from fastapi import APIRouter, File, UploadFile
from sqlalchemy import or_, select

from app.models import Dataset
from app.schemas import DatasetPatch
from app.security import CurrentUser, Db, OwnedDataset, VisibleDataset
from app.services import audit, datasets, uploads

router = APIRouter(prefix="/datasets")


@router.post("", status_code=201)
def upload(user: CurrentUser, db: Db, file: Annotated[UploadFile, File()]) -> dict:
    db.rollback()  # release the write lock while the file is copied and checked
    stored = uploads.receive(file.filename or "", file.file)
    try:
        dataset = datasets.create(db, user, file.filename or "", stored)
        db.commit()
    finally:
        stored.path.unlink(missing_ok=True)  # already moved away on success
    return datasets.summary(db, dataset, user)


@router.get("")
def list_datasets(user: CurrentUser, db: Db) -> dict:
    rows = db.scalars(
        select(Dataset).where(or_(Dataset.owner_id == user.id, Dataset.visibility == "ALL"),
                              Dataset.status != "DELETING").order_by(Dataset.id.desc())
    )
    return {"items": [datasets.summary(db, d, user) for d in rows]}


@router.get("/{dataset_id}")
def get_dataset(dataset: VisibleDataset, user: CurrentUser, db: Db) -> dict:
    return datasets.detail(db, dataset, user)


@router.patch("/{dataset_id}")
def patch_dataset(body: DatasetPatch, dataset: OwnedDataset, user: CurrentUser, db: Db) -> dict:
    changes = body.model_dump(exclude_unset=True)
    if changes.get("visibility") and changes["visibility"] != dataset.visibility:
        audit.record(db, "SHARING_CHANGED", "dataset", dataset.id, user.id, {"visibility": changes["visibility"]})
    for key, value in changes.items():
        if value is not None or key == "description":
            setattr(dataset, key, value or None)
    if "name" in changes or "description" in changes:
        audit.record(db, "DATASET_UPDATED", "dataset", dataset.id, user.id, {"fields": sorted(changes)})
    db.commit()
    return datasets.detail(db, dataset, user)


@router.delete("/{dataset_id}", status_code=204)
def delete_dataset(dataset: OwnedDataset, user: CurrentUser, db: Db) -> None:
    datasets.mark_for_deletion(db, dataset, user)
    db.commit()
