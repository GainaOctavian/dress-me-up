from typing import List

from starlette import status
from fastapi.exceptions import HTTPException
from pymongo.synchronous.database import Database

from app.backend.common import queue
from app.backend.common.db import models
from app.backend.common.storage import s3
from app.backend.api.src.dto.input import body as dto_in
from app.backend.api.src.dto.output import body as dto_out
from app.backend.api.src.repositories import body as bodies_repo


def _db(error: str, fn, *args):
    try:
        return fn(*args)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_424_FAILED_DEPENDENCY,
            detail=f"{error}: {str(e)}"
        )


def to_out(body: models.Body) -> dto_out.BodyOut:
    return dto_out.BodyOut(
        id=body.id,
        kind=body.kind,
        gender=body.gender,
        format=body.format,
        poses={
            name: dto_out.BodyPoseOut(**pose.model_dump(), image_url=s3.presigned_get(pose.image_key))
            for name, pose in body.poses.items()
        },
        measurements_cm=body.measurements_cm,
        input_cm=body.input_cm,
        status=body.status,
        error=body.error,
        notes=body.notes,
        pending=body.pending,
        previous=dto_out.BodyVersionOut(gender=body.previous.gender, input_cm=body.previous.input_cm,
                                        measurements_cm=body.previous.measurements_cm)
        if body.previous else None,
    )


def get_bodies(db: Database, user_id: str) -> List[models.Body]:
    data = _db("Error retrieving bodies", bodies_repo.find_visible_bodies, db, user_id)
    return [models.Body(**b) for b in data]


def get_body(db: Database, body_id: str, user_id: str) -> models.Body:
    data = _db("Error retrieving body", bodies_repo.find_body_by_id, db, body_id)
    # someone else's personal body is reported as missing, not forbidden
    if not data or data.get("owner_id") not in (None, user_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Body {body_id} not found"
        )
    return models.Body(**data)


def save_my_body(db: Database, user_id: str, request: dto_in.SaveMyBody) -> models.Body:
    """Plan 16a: (re)build the user's body from their measurements. The
    renderer fits Anny to them and renders every pose (`body_build`, ~1.5
    min); until then the body is `building` and keeps its old poses."""
    data = _db("Error retrieving body", bodies_repo.find_user_body, db, user_id)
    pending = request.model_dump(exclude_none=True)
    if data:  # the current version stays until the build succeeds
        body = models.Body(**data).model_copy(update={"status": "building", "error": None, "pending": pending})
    else:
        body = models.Body(owner_id=user_id, kind=models.BodyKind.USER, gender=request.gender, poses={},
                           status="building", pending=pending)
    _db("Error saving body", bodies_repo.replace_body, db, body)
    try:
        queue.publish(queue.BODY_QUEUE, {"body_id": body.id})
    except Exception:  # RabbitMQ down: say so instead of "building" forever; saving again retries
        body = body.model_copy(update={
            "status": "failed", "error": "The build couldn't be started. Please try again in a minute."})
        _db("Error saving body", bodies_repo.replace_body, db, body)
    return body


def delete_my_body(db: Database, user_id: str) -> None:
    """Removes the doc and every object right away. Outfits dressed on it go
    back to the mannequin of the same gender (and re-render)."""
    from app.backend.api.src.services import outfit as outfit_service  # it imports us
    data = _db("Error retrieving body", bodies_repo.find_user_body, db, user_id)
    if not data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="You have no body model")
    body = models.Body(**data)
    _db("Error deleting body", bodies_repo.delete_body_by_id, db, body.id)
    for pose in [*body.poses.values(), *(body.previous.poses.values() if body.previous else ())]:
        for key in (pose.image_key, pose.params_key):
            if key:
                try:
                    s3.delete(key)
                except Exception:
                    pass  # best effort, like image_service.delete_asset
    outfit_service.move_off_body(db, body.id, f"mannequin_{body.gender}")


def restore_previous(db: Database, user_id: str) -> models.Body:
    """Swap the current version and the previous one (no rebuild: both are
    stored); outfits on it re-render."""
    from app.backend.api.src.services import outfit as outfit_service  # it imports us
    data = _db("Error retrieving body", bodies_repo.find_user_body, db, user_id)
    body = models.Body(**data) if data else None
    if not body or not body.previous:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="There's no previous version")
    if body.status == "building":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Your body is being rebuilt; wait for it to finish")
    restored = models.Body(**{**body.model_dump(by_alias=True), **body.previous.model_dump(),
                              "previous": body.version().model_dump(), "status": "ready", "error": None,
                              "pending": None})
    _db("Error saving body", bodies_repo.replace_body, db, restored)
    outfit_service.rerender_body(db, body.id)
    return restored


PHOTO_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
MAX_PHOTO_BYTES = 10 * 1024 * 1024


def start_measure(db: Database, user_id: str, height_cm: float, front, side=None) -> models.BodyMeasureJob:
    """Plan 16a step 2: store the photos privately and queue the worker,
    which measures and then deletes them. `front`/`side`: (bytes, mime)."""
    job = models.BodyMeasureJob(owner_id=user_id, height_cm=height_cm, front_key="", side_key=None)
    photos = {name: p for name, p in (("front", front), ("side", side)) if p is not None}
    for name, (data, mime) in photos.items():  # all checked before anything is stored
        if mime not in PHOTO_TYPES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"The {name} photo must be a JPEG, PNG or WebP image")
        if len(data) > MAX_PHOTO_BYTES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"The {name} photo is too large (max 10 MB)")
    keys = {}
    for name, (data, mime) in photos.items():
        keys[name] = f"bodies/{user_id}/measure/{job.id}/{name}.{PHOTO_TYPES[mime]}"
        _db("Error storing photo", s3.put_bytes, keys[name], data, mime)
    job.front_key, job.side_key = keys["front"], keys.get("side")
    _db("Error saving measure job", bodies_repo.insert_measure_job, db, job)
    try:
        queue.publish(queue.MEASURE_QUEUE, {"job_id": job.id})
    except Exception:  # the worker's sweeper fails stale jobs and deletes their photos
        pass
    return job


def get_measure(db: Database, user_id: str, job_id: str) -> dto_out.MeasureJobOut:
    data = _db("Error retrieving measure job", bodies_repo.find_measure_job, db, job_id)
    if not data or data["owner_id"] != user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Measurement not found")
    job = models.BodyMeasureJob(**data)
    return dto_out.MeasureJobOut(id=job.id, status=job.status, result=job.result, error=job.error)
