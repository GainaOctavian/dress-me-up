from typing import Any, Dict, List, Optional

from pydantic import BaseModel

from app.backend.common.db import models


class BodyPoseOut(models.BodyPose):
    image_url: str  # presigned, 24h


class BodyVersionOut(BaseModel):
    """The version a rebuild replaced (POST /bodies/me/restore brings it back)"""
    gender: str
    input_cm: Dict[str, float]
    measurements_cm: Dict[str, float]


class BodyOut(BaseModel):
    id: str
    kind: models.BodyKind
    gender: str
    format: int
    poses: Dict[str, BodyPoseOut]
    measurements_cm: Dict[str, float]
    # user bodies (plan 16): what they typed, and the build's state
    input_cm: Dict[str, float] = {}
    status: str = "ready"  # building | ready | failed
    error: Optional[str] = None
    notes: List[str] = []  # what the fit couldn't match
    pending: Optional[Dict[str, Any]] = None  # the measurements being built (or that failed)
    previous: Optional[BodyVersionOut] = None


class MeasureJobOut(BaseModel):
    id: str
    status: str  # queued | done | failed
    result: Dict[str, float] = {}  # chest/waist/hips/neck/thigh/calf/shoulder_width/inseam _cm
    error: Optional[str] = None


class GetMeasureJob(BaseModel):
    job: MeasureJobOut


class GetBody(BaseModel):
    body: BodyOut


class GetAllBodies(BaseModel):
    bodies: List[BodyOut]
