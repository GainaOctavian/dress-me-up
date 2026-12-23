"""Queue a render for every dressed outfit that has no 3D model yet (renders
made before the GLB export), or for all of them with `all` (after renderer
changes).

  docker compose -f app/infra/compose/compose.yaml exec renderer python -m app.backend.renderer.backfill [all]
"""
import sys

from app.backend.common import renders
from app.backend.common.db.db import get_db


def main(everything: bool) -> None:
    query = {"body_id": {"$ne": None}}
    if not everything:
        query["render.model_key"] = None  # also matches outfits never rendered
    print(f"queued {renders.queue_renders(get_db(), query)} outfit render(s)")


if __name__ == "__main__":
    main(sys.argv[1:] == ["all"])
