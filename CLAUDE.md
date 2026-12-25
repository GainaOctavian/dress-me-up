# dress-me-up

Wardrobe / outfit app: FastAPI + MongoDB backend, Expo (React Native) mobile client.

## Layout

- `app/backend/api/` — the FastAPI service (the only backend that does anything today). See `app/backend/CLAUDE.md`.
- `app/backend/common/` — code shared across backend services: Mongo models (`db/models.py`), DB dependency (`db/db.py`), id/password helpers (`stringproc/`).
- `app/backend/worker/` — image worker (RabbitMQ consumer): background removal + indigo glow, color/tag/category/neckline suggestions (FashionSigLIP). See `app/backend/CLAUDE.md` → Worker.
- `app/backend/renderer/` — 3D renderer (RabbitMQ consumer, plan 19): dresses the Anny mannequin with 3D garments and accessories (MakeHuman CC0/CC-BY, `app/infra/clothes/`, suits split into jackets/ties by `split_parts.py`) textured from the item photos taken apart into colour / seamless pattern tile / print decals (`fabric.py`), cut to the item's photo (`shape.py`) with collars, cuffs and bands grown on (`trims.py`), geometric push-out against clipping (`collision.py`), materials by fabric type (`shading.py`), Blender render per outfit/pose plus a baked GLB for the app's 3D viewer (`glb.py`). See `app/backend/CLAUDE.md` → 3D renderer.
- `app/backend/file-service/` — placeholder, empty `main.py`.
- `app/infra/body-assets/` — the built-in mannequins: `render_bodies.py` (runs in the renderer image, uses `app/backend/renderer/bodies.py`) → `out/` (committed renders + keypoints + pose params), `seed.py` uploads them. User bodies (plan 16a) go through the same code online, built by the renderer from the user's measurements. See `app/backend/CLAUDE.md` → Bodies.
- `app/mobile/` — Expo app. See `app/mobile/CLAUDE.md`.
- `app/infra/compose/` — local stack: `compose.yaml` runs the API, the image worker, the 3D renderer, SeaweedFS (S3-compatible, port 8333; MinIO stopped publishing images) and RabbitMQ (5672, UI on 15672 guest/guest). MongoDB is Atlas via `MONGODB_URI` in `app/.env` (gitignored; also `DB_NAME`, `SECRET_KEY`); add `-f compose.local-db.yaml` for a local Mongo instead. Host-specific values go in `app/infra/compose/.env` (gitignored): `API_PORT` (the user's 8080 is taken, they use 8000), `S3_PUBLIC_ENDPOINT_URL` (LAN IP, so presigned URLs work from the phone) and `CORS_ORIGINS` (Expo web dev servers, e.g. `http://localhost:8090,http://localhost:8091`; unset = no CORS).
- Test data: account `admin@test.io` (password given by the user) has "Test wardrobe" with 18 seeded items (Wikimedia Commons photos, processed by the worker) and a "Smart casual" outfit. Attribution: `docs/claude-plans/seed-attribution.md`.
- Run everything: `docker compose -f app/infra/compose/compose.yaml up -d --build`.
- `bin/dress-me-up-ctl.py` — the app's ctl: drives everything the app does through the API, one command per line (standard library only). Cheat sheet: `.claude/skills/dress-me-up/SKILL.md`; tests: `python bin/test_ctl.py` (fake API, no stack needed).
- `docs/` — diagrams (class diagram, sequence diagram). `docs/claude-plans/` (gitignored) holds per-feature implementation plans derived from them; start from `00-overview.md`.

## Conventions

- Branches: `api/<feature>`, `ui/<feature>`; PRs into `main`.
- Commit messages: `feat(api): ...`, `feat(ui): ...`, `fix(api): ...`.
- Everything user-facing is English (UI copy, API messages). Some older code comments are Romanian; new ones in English.
- Never commit without the user's explicit OK, and never add `Co-Authored-By` trailers.
- Before handing a UI feature over for testing, run it end-to-end in Expo web (see `app/mobile/CLAUDE.md` → E2E testing), not just `tsc`.
- No test suite yet. For backend changes, a quick check with FastAPI `TestClient` + `mongomock` (override `get_db`) works well — keep it in a scratch dir unless asked to add tests.

## Personal conventions

- Claude doesn't commit by default (side sessions and worktrees included) and doesn't offer to. When work is ready, give the user the commit message; the user commits, and Claude may check the result with read-only git (`git log`, `git show`, `git status`). Only when the user explicitly asks Claude to commit does Claude make that commit. Never push or merge. No `Co-Authored-By` or any Claude attribution in messages.
- Commit messages: `feat(<area>): ...`, `fix(<area>): ...`. Branches: `<area>/<feature>`, PRs into `main`.
- Claude may create and switch branches itself, from up-to-date `main`. Branches are broad and long-lived (several features/phases), not one per feature: the user commits on them at each milestone and merges rarely. Claude never merges; suggest a merge into `main` only at a real milestone (a coherent set of features done and verified), not after every feature.
- Planning stays out of the repo: per-feature plans go in `docs/claude-plans/` (gitignored), starting from `00-overview.md`. Update them as work happens (status, decisions, deviations).
- Documentation that helps a reader of the code goes IN the repo, under `docs/`: diagrams (Mermaid preferred, renders on GitHub), architecture notes, data models. Every few features, propose a new or updated diagram/doc when the structure changed.
- Keep `CLAUDE.md` files current as the code changes.
- Before handing a feature over for testing, run it end-to-end in the real app and click through it, not just type-check/build. Then list the exact steps the user must run.
- Tests and test data never touch the user's real data/files: separate buckets/DBs/folders, never bulk-clean shared storage.
- Everything user-facing is English (UI copy, messages, new code comments). Chat with the user may be in Romanian.
- Every app we build together has a ctl (`<app>-ctl`): a line-based command language over the app's own commands, plus built-ins for what needs a dialog or the mouse, a local opt-in endpoint (127.0.0.1 + token), a CLI and a repo skill (`.claude/skills/<app>/SKILL.md`). Build it with the first features and keep it current with every feature, in the same change: the feature must work from a script, `help` and the skill list it, and the ctl tests cover it. A feature isn't done until the ctl can drive it.