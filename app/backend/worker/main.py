"""Image processing worker (plan 04).

Consumes `image_processing` jobs ({"image_asset_id", "attempt"}), runs the
pipeline in processing.py, stores the cutout and suggestions on the asset,
and fills in empty colors/tags/categories of the item that uses it.
A sweeper thread re-queues stuck assets and deletes abandoned uploads.
"""
import io
import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pika
from PIL import Image

from app.backend.common import queue, renders
from app.backend.common.db import models
from app.backend.common.db.db import get_db
from app.backend.common.storage import s3
from app.backend.worker import anchors, body_measure, pose, processing

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("worker")

MAX_ATTEMPTS = 3
SWEEP_EVERY = 300  # seconds
Status = models.ImageAssetStatus


def _assets():
    return get_db().get_collection(models.ImageAsset.COLLECTION_NAME)


def _items():
    return get_db().get_collection(models.Item.COLLECTION_NAME)


def merge_into_item(asset_id: str, result: dict) -> None:
    """Fill what the user left empty; never overwrite their input
    (tags are merged, colors/categories/subcategory only set when empty)."""
    item = _items().find_one({"image_asset_id": asset_id})
    if not item:
        return  # not saved yet; the form reads suggestions from the asset
    update = {}
    if not item.get("colors") and "colors" in result:
        update["colors"] = result["colors"]
    categories = item.get("categories") or []
    if not categories and result.get("category"):
        update["categories"] = categories = [result["category"]]
    # only a type that agrees with the item's category (the user may have
    # picked "top" for something the model calls a coat)
    if (not item.get("subcategory") and result.get("subcategory")
            and result["category"] in categories):
        update["subcategory"] = result["subcategory"]
    merged = list(dict.fromkeys((item.get("tags") or []) + result["tags"]))
    if merged != (item.get("tags") or []):
        update["tags"] = merged
    if update:
        _items().update_one({"_id": item["_id"]}, {"$set": update})


def handle(asset_id: str) -> None:
    asset = _assets().find_one({"_id": asset_id})
    if not asset:
        log.info("asset %s gone, skipping", asset_id)
        return
    if asset["status"] not in (Status.READY, Status.FAILED, Status.PROCESSING):
        log.info("asset %s is %s, skipping", asset_id, asset["status"])
        return  # already processed (redelivery) or never uploaded
    _assets().update_one({"_id": asset_id}, {"$set": {
        "status": Status.PROCESSING,
        "metadata.processing_started_at": datetime.now(timezone.utc),
    }})

    started = time.monotonic()
    result = processing.process(s3.get_bytes(asset["s3_key"]))
    key = f"processed/{asset['owner_id']}/{asset_id}.png"
    s3.put_bytes(key, result["png"], "image/png")
    plain_key = f"processed/{asset['owner_id']}/{asset_id}_plain.png"
    s3.put_bytes(plain_key, result["plain_png"], "image/png")

    _assets().update_one({"_id": asset_id}, {"$set": {
        "status": Status.PROCESSED,
        "processed_s3_key": key,
        "plain_s3_key": plain_key,
        "width": result["width"],
        "height": result["height"],
        "metadata.colors": result["colors"],
        "metadata.tags": result["tags"],
        "metadata.category": result["category"],
        "metadata.subcategory": result["subcategory"],
        "metadata.neck": result["neck"],
        "metadata.fit": result["fit"],
        "metadata.model": "u2net + plain-bg mask + FashionSigLIP",
        "metadata.seconds": round(time.monotonic() - started, 2),
    }})
    merge_into_item(asset_id, result)
    # outfits already wearing it (new photo on an old item, or an outfit made
    # before the cutout was ready) were rendered without this photo
    item = _items().find_one({"image_asset_id": asset_id}, {"_id": 1})
    if item:
        renders.rerender(get_db(), renders.outfits_wearing(get_db(), item["_id"]))
    log.info("asset %s processed in %.1fs: %s %s %s", asset_id,
             time.monotonic() - started, result["category"], result["colors"], result["tags"])


def suggest_only(asset_id: str) -> None:
    """Re-run just the suggestions on an already processed cutout
    (backfill after the garment vocabulary changes, e.g. plan 11 types)."""
    asset = _assets().find_one({"_id": asset_id})
    if not asset or asset.get("status") != Status.PROCESSED:
        return
    cutout = Image.open(io.BytesIO(s3.get_bytes(asset["processed_s3_key"]))).convert("RGBA")
    result = processing.suggest(cutout)
    _assets().update_one({"_id": asset_id}, {"$set": {
        "metadata.subcategory": result["subcategory"],
        "metadata.neck": result["neck"],
        "metadata.category": result["category"],
    }})
    merge_into_item(asset_id, result)
    log.info("asset %s suggestions refreshed: %s", asset_id, result["subcategory"])


def fit_only(asset_id: str) -> None:
    """Compute garment anchors on an already processed cutout (plan 13 backfill)."""
    asset = _assets().find_one({"_id": asset_id})
    if not asset or asset.get("status") != Status.PROCESSED:
        return
    cutout = Image.open(io.BytesIO(s3.get_bytes(asset["processed_s3_key"]))).convert("RGBA")
    fit = anchors.anchors(np.asarray(cutout.getchannel("A")))
    _assets().update_one({"_id": asset_id}, {"$set": {"metadata.fit": fit}})
    log.info("asset %s anchors: %s", asset_id, fit)


def on_message(channel, method, _props, body):
    msg = json.loads(body)
    asset_id, attempt = msg["image_asset_id"], msg.get("attempt", 1)
    try:
        if msg.get("suggest_only") or msg.get("fit_only"):
            (suggest_only if msg.get("suggest_only") else fit_only)(asset_id)
            channel.basic_ack(delivery_tag=method.delivery_tag)
            return
        handle(asset_id)
    except Exception:
        log.exception("asset %s failed (attempt %d)", asset_id, attempt)
        if attempt < MAX_ATTEMPTS:
            queue.publish(queue.IMAGE_QUEUE, {"image_asset_id": asset_id, "attempt": attempt + 1})
        else:
            # the item keeps showing the original photo
            _assets().update_one({"_id": asset_id}, {"$set": {"status": Status.FAILED}})
    channel.basic_ack(delivery_tag=method.delivery_tag)


def _measure_jobs():
    return get_db().get_collection(models.BodyMeasureJob.COLLECTION_NAME)


def _drop_photos(job: dict) -> None:
    for key in (job.get("front_key"), job.get("side_key")):
        if key:
            try:
                s3.delete(key)
            except Exception:
                log.exception("measure %s: photo %s not deleted", job["_id"], key)


def measure_body(job_id: str) -> None:
    """Plan 16a step 2: girths from the user's photos; the photos are
    deleted whatever happens."""
    job = _measure_jobs().find_one({"_id": job_id})
    if not job or job.get("status") != "queued":
        return
    try:
        def load(key):
            image = Image.open(io.BytesIO(s3.get_bytes(key))).convert("RGB")
            image.thumbnail((1600, 1600))  # the matte's size: joints and matte share pixels
            return image, processing.person_alpha(image)

        side = load(job["side_key"])[1] if job.get("side_key") else None
        image, front = load(job["front_key"])
        joints = None
        ys, xs = np.nonzero(front > 128)
        if len(xs):
            try:
                joints = pose.joints(image, (xs.min(), ys.min(), xs.max(), ys.max()))
            except Exception:  # no pose model: everything but the arms still works
                log.exception("measure %s: pose failed", job_id)
        result = body_measure.measure(front, job["height_cm"], side, joints)
        result.pop("rows")
        _measure_jobs().update_one({"_id": job_id}, {"$set": {"status": "done", "result": result}})
        log.info("measure %s: %s", job_id, result)
    except body_measure.MeasureError as e:
        _measure_jobs().update_one({"_id": job_id}, {"$set": {"status": "failed", "error": str(e)}})
    except Exception:
        log.exception("measure %s failed", job_id)
        _measure_jobs().update_one({"_id": job_id}, {"$set": {
            "status": "failed", "error": "We couldn't measure these photos. Please try again."}})
    finally:
        _drop_photos(job)


def on_measure(channel, method, _props, body):
    measure_body(json.loads(body)["job_id"])
    channel.basic_ack(delivery_tag=method.delivery_tag)


def sweep() -> None:
    """Re-queue assets stuck in ready/processing; delete uploads nobody
    attached within a day (picked a photo, then cancelled)."""
    now = datetime.now(timezone.utc)
    # measure jobs nobody picked up (queue down): fail them, drop the photos
    for job in _measure_jobs().find({"status": "queued", "created_at": {"$lt": now - timedelta(minutes=30)}}):
        _measure_jobs().update_one({"_id": job["_id"]}, {"$set": {
            "status": "failed", "error": "Measuring took too long. Please try again."}})
        _drop_photos(job)
    stuck = _assets().find({"$or": [
        {"status": Status.READY, "uploaded_at": {"$lt": now - timedelta(minutes=5)}},
        {"status": Status.PROCESSING,
         "metadata.processing_started_at": {"$lt": now - timedelta(minutes=10)}},
    ]}, {"_id": 1})
    for a in stuck:
        log.info("sweeper: re-queue %s", a["_id"])
        queue.publish(queue.IMAGE_QUEUE, {"image_asset_id": a["_id"]})

    abandoned = _assets().find({
        "attached": {"$ne": True},
        "uploaded_at": {"$lt": now - timedelta(hours=24)},
    })
    for a in abandoned:
        # older assets (before `attached` existed) may be in use: check items
        if _items().find_one({"image_asset_id": a["_id"]}, {"_id": 1}):
            _assets().update_one({"_id": a["_id"]}, {"$set": {"attached": True}})
            continue
        for key in (a.get("s3_key"), a.get("processed_s3_key"), a.get("plain_s3_key")):
            if key:
                s3.delete(key)
        _assets().delete_one({"_id": a["_id"]})
        log.info("sweeper: deleted abandoned upload %s", a["_id"])


def sweeper_loop() -> None:
    while True:
        try:
            sweep()
        except Exception:
            log.exception("sweep failed")
        time.sleep(SWEEP_EVERY)


def main() -> None:
    log.info("loading models…")
    processing._rembg_session()
    processing._prompts()
    threading.Thread(target=sweeper_loop, daemon=True).start()
    while True:  # reconnect forever: RabbitMQ may restart under us
        try:
            connection = pika.BlockingConnection(pika.URLParameters(queue.RABBITMQ_URL))
            channel = connection.channel()
            channel.basic_qos(prefetch_count=1)
            for name, callback in ((queue.IMAGE_QUEUE, on_message), (queue.MEASURE_QUEUE, on_measure)):
                channel.queue_declare(queue=name, durable=True)
                channel.basic_consume(queue=name, on_message_callback=callback)
            log.info("waiting for jobs on %s, %s", queue.IMAGE_QUEUE, queue.MEASURE_QUEUE)
            channel.start_consuming()
        except (pika.exceptions.AMQPConnectionError, OSError):  # OSError: "rabbitmq" not resolvable yet
            log.warning("RabbitMQ unavailable, retrying in 5s")
            time.sleep(5)


if __name__ == "__main__":
    main()
