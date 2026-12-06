from typing import Literal, Optional

from pydantic import BaseModel, Field


class SaveMyBody(BaseModel):
    """Plan 16a: the user's measurements; the renderer fits Anny to them.
    Height and weight are enough; every other measurement (the detailed
    ones are behind "More measurements" in the app) makes the shape closer.
    Keys must match the renderer's bodies.LOCAL + "_cm"."""
    gender: Literal["male", "female"]
    height_cm: float = Field(ge=130, le=205)  # the body images' frame fits up to ~2.03 m
    weight_kg: float = Field(ge=35, le=200)
    chest_cm: Optional[float] = Field(default=None, ge=60, le=170)
    waist_cm: Optional[float] = Field(default=None, ge=45, le=170)
    hips_cm: Optional[float] = Field(default=None, ge=60, le=180)
    # detailed (tailor's) measurements
    underbust_cm: Optional[float] = Field(default=None, ge=55, le=160)
    belly_cm: Optional[float] = Field(default=None, ge=50, le=190)
    neck_cm: Optional[float] = Field(default=None, ge=25, le=65)
    shoulder_width_cm: Optional[float] = Field(default=None, ge=30, le=70)
    upper_arm_cm: Optional[float] = Field(default=None, ge=18, le=65)
    forearm_cm: Optional[float] = Field(default=None, ge=15, le=50)
    wrist_cm: Optional[float] = Field(default=None, ge=11, le=30)
    arm_length_cm: Optional[float] = Field(default=None, ge=40, le=85)
    thigh_cm: Optional[float] = Field(default=None, ge=35, le=110)
    calf_cm: Optional[float] = Field(default=None, ge=25, le=70)
    inseam_cm: Optional[float] = Field(default=None, ge=55, le=105)
