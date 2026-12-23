"""Queueing 3D renders (plan 19), shared by the API (outfit saves, item
changes), the worker (a photo got processed) and the renderer (a body was
rebuilt, backfill)."""
import logging
from typing import List, Optional

from pymongo import ReturnDocument

from app.backend.common import queue
from app.backend.common.db import models

log = logging.getLogger(__name__)


def queue_render(db, outfit_id: str) -> bool:
    """Bump a dressed outfit's render version and publish the job; the
    current image stays until the new one replaces it. False when there's
    nothing to render (deleted, free canvas) or the queue is down: then the
    render is marked failed, `queued` would keep clients polling for nothing."""
    outfits = db.get_collection(models.Outfit.COLLECTION_NAME)
    dressed = {"_id": outfit_id, "body_id": {"$ne": None}}
    # field by field: the renderer may be storing a finished image right now,
    # and writing the whole subdocument back would bring the old one's key back
    after = outfits.find_one_and_update(
        {**dressed, "render.version": {"$exists": True}},
        {"$set": {"render.status": "queued", "render.error": None, "render.attempts": 0},
         "$inc": {"render.version": 1}},
        return_document=ReturnDocument.AFTER,
    ) or outfits.find_one_and_update(  # first render: `render` is null, no fields to set in it
        {**dressed, "render": None},
        {"$set": {"render": models.OutfitRender(version=1).model_dump()}},
        return_document=ReturnDocument.AFTER,
    )
    if not after:
        return False
    version = after["render"]["version"]
    try:
        queue.publish(queue.RENDER_QUEUE, {"outfit_id": outfit_id, "version": version})
    except Exception as e:
        log.warning("Could not queue the render of outfit %s: %s", outfit_id, e)
        outfits.update_one(
            {"_id": outfit_id, "render.version": version},
            {"$set": {"render.status": "failed", "render.error": "The render queue is unavailable"}},
        )
        return False
    return True


def queue_renders(db, query: dict) -> int:
    """Queue every dressed outfit matching `query`; how many were queued."""
    ids = [o["_id"] for o in db.get_collection(models.Outfit.COLLECTION_NAME).find(query, {"_id": 1})]
    return sum(queue_render(db, i) for i in ids)


def outfits_wearing(db, item_id: str, wardrobe_id: Optional[str] = None) -> List[str]:
    """Ids of the dressed outfits that show this item (only that wardrobe's, if given)"""
    query = {
        "body_id": {"$ne": None},
        "items": {"$elemMatch": {"item_id": item_id, "visible": {"$ne": False}}},
    }
    if wardrobe_id:
        query["wardrobe_id"] = wardrobe_id
    return [o["_id"] for o in db.get_collection(models.Outfit.COLLECTION_NAME).find(query, {"_id": 1})]


def rerender(db, outfit_ids: List[str]) -> None:
    """Best effort, after an item changed: a render that can't be queued must
    not fail the change that caused it."""
    for outfit_id in outfit_ids:
        try:
            queue_render(db, outfit_id)
        except Exception:
            log.exception("outfit %s not queued for a new render", outfit_id)
