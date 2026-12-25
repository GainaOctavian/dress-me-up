#!/usr/bin/env python3
"""dress-me-up-ctl: drive the app from a script, one command per line.

  python bin/dress-me-up-ctl.py login you@example.com
  python bin/dress-me-up-ctl.py state
  python bin/dress-me-up-ctl.py outfit set Friday pose=walk
  python bin/dress-me-up-ctl.py -f script.txt      (or a script on stdin: -f -)

Talks to the API, which is what the mobile app does for every action (the app
itself runs on a phone, where no local endpoint could be reached). Standard
library only. `help` lists the commands; docs: .claude/skills/dress-me-up/SKILL.md.

Exit codes: 0 ok, 1 stopped at an error, 2 the API isn't reachable.
"""
import getpass
import json
import mimetypes
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import Counter
from pathlib import Path

HELP = """\
login <email>                         password: DRESS_ME_UP_PASSWORD or a prompt
logout                                forget the saved token
state                                 the account in a few lines
profile [name=.. private=yes|no]
wardrobes                             name, role, items
wardrobe new <name> [description]     | rename <w> <name> | delete <w> | leave <w>
wardrobe share <w> <email> <role>     role: owner editor viewer | unshare <w> <user id>
items [wardrobe]                      mine, or a wardrobe's
item <i>                              one item in full
item new <name> photo=<path> wardrobe=<w> [type= tags=a,b colors=a,b]
item set <i> name= type= category= tags= colors= photo=
item put <i> <w>                      into a wardrobe | take <i> <w> out | delete <i>
types [word]                          garment types for type=: the families, or all that match
outfits [wardrobe]
outfit <o>                            one outfit in full, layers bottom to top as saved
outfit new <name> items=a,b [wardrobe=<w> body=male|female|me pose=]
outfit set <o> name= body=male|female|me|none pose= shared=yes|no
outfit wear <o> <item>                add | strip <o> <item> remove | delete <o>
outfit layer <o> <item> tucked=yes|no|auto into_shoes=yes|no open=yes|no|auto visible=yes|no offset=<n>
outfit save <o> image|model <path>    download the 3D render (webp) or the 3D model (glb)
body                                  mannequins, poses and my body
body set gender= height= weight= [chest= waist= hips= neck= inseam= ...]   cm / kg
body measure height= front=<photo> [side=<photo>]   prints the measurements, builds nothing
body restore                          the version before the last build | delete
friends                               and pending requests
friend add <email>                    | accept <email> | decline <email> | remove <email>
feed                                  what friends shared
wait outfit <o> [seconds]             until the render is done | item <i> photo processed | body built
help
Names match by exact name, id, or the start of either. Quote spaces: "Smart casual"."""

MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
CATEGORY_SLOT = {  # utils/outfitLayout.ts: where an item starts on the free canvas (x, y, z, scale)
    "outerwear": (0.5, 0.3, 3, 1.15), "top": (0.5, 0.28, 2, 1), "dress": (0.5, 0.42, 2, 1.3),
    "bottom": (0.5, 0.6, 1, 1.05), "shoes": (0.5, 0.88, 0, 0.6), "accessory": (0.82, 0.14, 4, 0.45),
    None: (0.18, 0.5, 0, 0.6),
}


class CtlError(Exception):
    """A command that can't run: the message is all the user sees."""


class Unreachable(Exception):
    pass


# ------------------------------------------------------------------ language

def parse(line: str) -> list:
    """Words of a line; "quotes" keep spaces (also in key="a b"), # starts a comment."""
    words = []
    for m in re.finditer(r'(?:[^\s"]|"[^"]*"|")+', line):
        word = m.group()
        if word.startswith("#"):
            break
        if word.count('"') % 2:
            raise CtlError("a quote is not closed")
        words.append(word.replace('"', ""))
    return words


def options(words: list, allowed: str, required: str = "") -> dict:
    """key=value words -> dict; unknown or missing keys are errors."""
    out, keys = {}, allowed.split()
    for w in words:
        key, eq, value = w.partition("=")
        if not eq or key not in keys:
            raise CtlError(f"unexpected '{w}' (options: {' '.join(k + '=' for k in keys)})")
        out[key] = value
    missing = [k for k in required.split() if not out.get(k)]
    if missing:
        raise CtlError("missing " + " ".join(k + "=" for k in missing))
    return out


def take(words: list, *names: str) -> list:
    """Exactly these positional arguments."""
    if len(words) != len(names):
        raise CtlError("expected " + " ".join(f"<{n}>" for n in names))
    return words


def yes(value: str) -> bool:
    if value.lower() not in ("yes", "no"):
        raise CtlError(f"'{value}': yes or no")
    return value.lower() == "yes"


def number(value: str, kind=float):
    try:
        return kind(value)
    except ValueError:
        raise CtlError(f"'{value}' is not a number") from None


def names(value: str) -> list:
    return [v.strip() for v in value.split(",") if v.strip()]


def find(things: list, wanted: str, what: str, label=lambda t: t["name"]) -> dict:
    """By exact name or id, else by the unique start of one."""
    w = wanted.lower()
    ident = lambda t: t.get("_id") or t.get("id")
    for test in (lambda t: ident(t) == wanted, lambda t: (label(t) or "").lower() == w,
                 lambda t: (label(t) or "").lower().startswith(w) or ident(t).startswith(wanted)):
        hits = [t for t in things if test(t)]
        if len(hits) == 1:
            return hits[0]
        if hits:
            raise CtlError(f"{len(hits)} {what}s match '{wanted}': "
                           + ", ".join(f"{label(t)} ({ident(t)[:8]})" for t in hits[:6]))
    raise CtlError(f"no {what} '{wanted}'")


# ------------------------------------------------------------------ transport

def multipart(fields: dict, files: list) -> tuple:
    """(body, content type); files = [(field, path, mime)] go last (S3 wants that)."""
    edge = uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        out.append(f'--{edge}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for k, path, mime in files:
        out.append(f'--{edge}\r\nContent-Disposition: form-data; name="{k}"; filename="{k}{path.suffix}"\r\n'
                   f"Content-Type: {mime}\r\n\r\n".encode() + path.read_bytes() + b"\r\n")
    return b"".join(out) + f"--{edge}--\r\n".encode(), f"multipart/form-data; boundary={edge}"


def photo(path: str) -> tuple:
    p = Path(path).expanduser()
    if not p.is_file():
        raise CtlError(f"no file {path}")
    mime = MIME.get(p.suffix.lower()) or mimetypes.guess_type(p.name)[0]
    if mime not in MIME.values():
        raise CtlError(f"{p.name}: a JPEG, PNG or WebP photo is needed")
    return p, mime


def data_file() -> Path:
    base = os.getenv("DRESS_ME_UP_CTL_DIR")  # tests use their own
    if not base:
        base = Path(os.getenv("APPDATA") or os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "dress-me-up"
    return Path(base) / "ctl.json"


def default_url() -> str:
    """The compose stack's port (API_PORT in its .env, else 8080)"""
    env = Path(__file__).resolve().parent.parent / "app/infra/compose/.env"
    m = re.search(r"^API_PORT=(\d+)", env.read_text(encoding="utf-8"), re.M) if env.is_file() else None
    return f"http://localhost:{m.group(1) if m else 8080}"


class Api:
    def __init__(self):
        try:
            self.saved = json.loads(data_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.saved = {}
        self.url = (os.getenv("DRESS_ME_UP_API") or self.saved.get("url") or default_url()).rstrip("/")
        # a token only goes back to the server that issued it
        self.token = self.saved.get("token") if self.saved.get("url") == self.url else None

    def save(self, **values) -> None:
        path = data_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # holds a token
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(values, f)

    def send(self, method: str, url: str, body=None, headers=None) -> bytes:
        req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                return res.read()
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")
            try:
                detail = json.loads(text)["detail"]
            except (ValueError, KeyError, TypeError):
                detail = text[:200] or e.reason
            if isinstance(detail, list):  # FastAPI validation errors
                detail = "; ".join(f"{d.get('loc', ['?'])[-1]}: {d.get('msg')}" for d in detail)
            if e.code == 401:
                detail = f"{detail} (login <email>)"
            raise CtlError(detail) from None
        except (urllib.error.URLError, OSError) as e:
            raise Unreachable(f"can't reach {urllib.parse.urlsplit(url).netloc}: {getattr(e, 'reason', e)}") from None

    def __call__(self, method: str, path: str, data=None, form=None, files=()):
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        body = None
        if form is not None:
            body, headers["Content-Type"] = multipart(form, list(files))
        elif data is not None:
            body, headers["Content-Type"] = json.dumps(data).encode(), "application/json"
        raw = self.send(method, f"{self.url}/api/v1{path}", body, headers)
        return json.loads(raw) if raw else None

    def login(self, email: str, password: str) -> None:
        body = urllib.parse.urlencode({"username": email, "password": password}).encode()
        raw = self.send("POST", f"{self.url}/api/v1/auth/token", body,
                        {"Content-Type": "application/x-www-form-urlencoded"})
        self.token = json.loads(raw)["access_token"]
        self.save(url=self.url, token=self.token)


# ------------------------------------------------------------------ commands

class Ctl:
    """Each `do_<word>` runs one command and returns its text. Everything is
    read again for every command: the app may have changed it meanwhile."""

    def __init__(self, api: Api, poll: float = 3.0):
        self.api, self.poll = api, poll

    def run(self, line: str) -> str:
        words = parse(line)
        if not words:
            return ""
        do = getattr(self, "do_" + words[0].lower(), None)
        if not do:
            raise CtlError(f"unknown command '{words[0]}' (help)")
        return do(words[1:]) or "ok"

    def sub(self, words: list, commands: dict, otherwise=None) -> str:
        """<noun> <verb> ..., or <noun> <name> to show one."""
        if words and words[0].lower() in commands:
            return commands[words[0].lower()](words[1:])
        if otherwise and len(words) == 1:
            return otherwise(words[0])
        raise CtlError("expected " + ("a name or " if otherwise else "") + " | ".join(commands))

    # --- lookups
    def me(self): return self.api("GET", "/users/me")["user"]
    def all_wardrobes(self): return self.api("GET", "/wardrobes/user/me/roles/")
    def wardrobe(self, name): return find(self.all_wardrobes()["wardrobes"], name, "wardrobe")
    def my_outfits(self): return self.api("GET", "/outfits/me")["outfits"]
    def outfit(self, name): return find(self.my_outfits(), name, "outfit")
    def bodies(self): return self.api("GET", "/bodies/")["bodies"]

    def all_items(self) -> list:
        """Mine plus those of every wardrobe I'm in"""
        found = {i["_id"]: i for i in self.api("GET", "/items/me")["items"]}
        for w in self.all_wardrobes()["wardrobes"]:
            found.update((i["_id"], i) for i in self.api("GET", f"/wardrobes/{w['_id']}/items")["items"])
        return list(found.values())

    def item(self, name): return find(self.all_items(), name, "item")

    def body_id(self, name: str) -> str:
        if name in ("male", "female"):
            return f"mannequin_{name}"
        for b in self.bodies():
            if name == b["id"] or (name == "me" and b["kind"] == "user"):
                return b["id"]
        raise CtlError("you have no body yet (body set ...)" if name == "me" else f"no body '{name}': male female me")

    # --- account
    def do_help(self, _): return HELP

    def do_login(self, words):
        email, = take(words, "email")
        self.api.login(email, os.getenv("DRESS_ME_UP_PASSWORD") or getpass.getpass(f"Password for {email}: "))
        return f"logged in at {self.api.url}"

    def do_logout(self, _):
        self.api.token = None
        self.api.save(url=self.api.url)

    def do_state(self, _):
        me, w, outfits = self.me(), self.all_wardrobes(), self.my_outfits()
        body = next((b for b in self.bodies() if b["kind"] == "user"), None)
        renders = [(o.get("render") or {}).get("status") for o in outfits]
        return "\n".join([
            f"{me.get('name') or '-'} <{me['email']}> at {self.api.url}",
            f"wardrobes {len(w['wardrobes'])}: " + ", ".join(
                f"{x['name']} ({w['item_counts'].get(x['_id'], 0)})" for x in w["wardrobes"]),
            f"outfits {len(outfits)}: rendering {renders.count('queued')}, failed {renders.count('failed')}",
            f"body {body['status'] if body else 'none'}, friends {len(me.get('friend_ids') or [])}",
        ])

    def do_profile(self, words):
        o = options(words, "name private")
        data = {k: v for k, v in (("name", o.get("name")),
                                  ("private_profile", yes(o["private"]) if "private" in o else None)) if v is not None}
        me = self.api("PUT", "/users/me", data)["user"] if data else self.me()
        return f"{me.get('name') or '-'} <{me['email']}> {'private' if me['private_profile'] else 'public'}"

    # --- wardrobes
    def do_wardrobes(self, _):
        me, w = self.me()["_id"], self.all_wardrobes()
        return "\n".join(f"{x['_id'][:8]} {x['name']}  {x['roles'].get(me)}  {w['item_counts'].get(x['_id'], 0)} items  "
                         f"{len(x['roles'])} member(s)" for x in w["wardrobes"]) or "no wardrobes"

    def do_wardrobe(self, words):
        def new(a):
            if len(a) not in (1, 2):
                raise CtlError("expected <name> [description]")
            w = self.api("POST", "/wardrobes/", {"name": a[0], "description": a[1] if len(a) > 1 else None})["wardrobe"]
            return f"{w['_id'][:8]} {w['name']}"

        def rename(a):
            w, name = take(a, "wardrobe", "name")
            self.api("PUT", f"/wardrobes/{self.wardrobe(w)['_id']}", {"name": name})

        def delete(a):
            self.api("DELETE", f"/wardrobes/{self.wardrobe(*take(a, 'wardrobe'))['_id']}")

        def leave(a):
            self.api("POST", f"/wardrobes/{self.wardrobe(*take(a, 'wardrobe'))['_id']}/leave")

        def share(a):
            w, email, role = take(a, "wardrobe", "email", "role")
            self.api("PUT", f"/wardrobes/{self.wardrobe(w)['_id']}/roles/by-email/", {"email": email, "role": role})

        def unshare(a):
            w, user = take(a, "wardrobe", "user id")
            self.api("DELETE", f"/wardrobes/{self.wardrobe(w)['_id']}/roles/{urllib.parse.quote(user, safe='')}")

        def show(name):
            w = self.wardrobe(name)
            return "\n".join([f"{w['_id']} {w['name']}" + (f": {w['description']}" if w.get("description") else ""),
                              *(f"  {role} {user}" for user, role in w["roles"].items())])
        return self.sub(words, dict(new=new, rename=rename, delete=delete, leave=leave, share=share, unshare=unshare), show)

    # --- items
    @staticmethod
    def item_line(i):
        return (f"{i['_id'][:8]} {i['name']}  {i.get('subcategory') or '/'.join(i.get('categories') or []) or '?'}"
                f"  photo {i.get('image_status') or 'none'}")

    def do_items(self, words):
        items = (self.api("GET", f"/wardrobes/{self.wardrobe(words[0])['_id']}/items") if words
                 else self.api("GET", "/items/me"))["items"]
        return "\n".join(map(self.item_line, items)) or "no items"

    def upload(self, path: str) -> str:
        p, mime = photo(path)
        target = self.api("POST", "/images/upload-url", {"mime_type": mime})
        if p.stat().st_size > target["max_bytes"]:
            raise CtlError(f"{p.name} is too large (max {target['max_bytes'] // 2 ** 20} MB)")
        body, content_type = multipart(target["fields"], [("file", p, mime)])
        self.api.send("POST", target["url"], body, {"Content-Type": content_type})
        self.api("POST", f"/images/{target['image_asset_id']}/uploaded")
        return target["image_asset_id"]

    def item_data(self, o: dict) -> dict:
        data = {}
        if o.get("name"):
            data["name"] = o["name"]
        if o.get("type"):
            table = self.api("GET", "/meta/layering")["subcategories"]
            if o["type"] not in table:
                raise CtlError(f"no type '{o['type']}' (types [word])")
            data["subcategory"] = o["type"]
            data["categories"] = [table[o["type"]]["category"]]
        if o.get("category"):
            data["categories"] = names(o["category"])
        for k in ("tags", "colors"):
            if k in o:
                data[k] = names(o[k])
        if o.get("photo"):
            data["image_asset_id"] = self.upload(o["photo"])
        return data

    def do_item(self, words):
        def new(a):
            if not a:
                raise CtlError("expected <name> photo= wardrobe=")
            o = options(a[1:], "photo wardrobe type category tags colors", "photo wardrobe")
            w = self.wardrobe(o["wardrobe"])  # checked before anything is uploaded
            data = self.item_data({**o, "name": a[0]})
            return self.item_line(self.api("POST", "/items/", {**data, "wardrobe_ids": [w["_id"]]})["item"])

        def change(a):
            if len(a) < 2:
                raise CtlError("expected <item> key=value ...")
            o = options(a[1:], "name type category tags colors photo")
            i = self.item(a[0])
            return self.item_line(self.api("PUT", f"/items/{i['_id']}", self.item_data(o))["item"])

        def move(method):
            def go(a):
                i, w = take(a, "item", "wardrobe")
                self.api(method, f"/wardrobes/{self.wardrobe(w)['_id']}/items/{self.item(i)['_id']}")
            return go

        def delete(a):
            self.api("DELETE", f"/items/{self.item(*take(a, 'item'))['_id']}")

        def show(name):
            i = self.item(name)
            return "\n".join([self.item_line(i), f"  id {i['_id']}",
                              *(f"  {k} {', '.join(i.get(k) or []) or '-'}" for k in ("categories", "tags", "colors")),
                              f"  in {len(i['wardrobe_ids'])} wardrobe(s)"])
        return self.sub(words, dict(new=new, set=change, put=move("PUT"), take=move("DELETE"), delete=delete), show)

    def do_types(self, words):
        table = self.api("GET", "/meta/layering")["subcategories"]
        if not words:  # hundreds of them: the families, with how many kinds each has
            kinds = Counter(v.get("family", k) for k, v in table.items())
            by = {}
            for k, n in kinds.items():
                by.setdefault(table[k]["category"], []).append(k + (f"+{n - 1}" if n > 1 else ""))
            return "\n".join([*(f"{c}: {' '.join(ks)}" for c, ks in by.items()),
                              f"{len(table)} types; +n = more kinds, see them with types <word>"])
        word, by = " ".join(words).lower(), {}
        for k, v in table.items():
            if word in f"{k} {v['label']} {v['category']} {v.get('family', '')} {v.get('words', '')}".lower():
                by.setdefault(v["category"], []).append(k)
        return "\n".join(f"{c}: {' '.join(ks)}" for c, ks in by.items()) or f"no type matches '{word}'"

    # --- outfits
    @staticmethod
    def render_state(o):
        r = o.get("render")
        return "free canvas" if not o.get("body_id") else "not rendered" if not r else r["status"]

    def outfit_line(self, o):
        body = (o.get("body_id") or "-").removeprefix("mannequin_")
        return (f"{o['_id'][:8]} {o['name']}  {len(o['items'])} items  {body if len(body) < 8 else 'me'}"
                f"/{o.get('pose_id') or '-'}  {self.render_state(o)}{'  shared' if o.get('shared') else ''}")

    def do_outfits(self, words):
        outfits = (self.api("GET", f"/wardrobes/{self.wardrobe(words[0])['_id']}/outfits")["outfits"] if words
                   else self.my_outfits())
        return "\n".join(map(self.outfit_line, outfits)) or "no outfits"

    @staticmethod
    def outfit_item(item: dict) -> dict:
        x, y, z, scale = CATEGORY_SLOT[next(iter(item.get("categories") or []), None)]
        return {"item_id": item["_id"], "z_index": z,
                "transform": {"translate": {"x": x, "y": y}, "scale": {"x": scale, "y": scale}}}

    def worn(self, outfit: dict, name: str) -> dict:
        """The outfit's entry for an item"""
        refs = [{"_id": k, "name": v["name"]} for k, v in outfit["item_refs"].items()]
        wanted = find(refs, name, "item in this outfit")["_id"]
        return next(oi for oi in outfit["items"] if oi["item_id"] == wanted)

    def put_outfit(self, outfit: dict, data: dict) -> str:
        return self.outfit_line(self.api("PUT", f"/outfits/{outfit['_id']}", data)["outfit"])

    def do_outfit(self, words):
        def new(a):
            if not a:
                raise CtlError("expected <name> items=a,b")
            o = options(a[1:], "items wardrobe body pose", "items")
            w = self.wardrobe(o["wardrobe"])["_id"] if o.get("wardrobe") else None
            pool = self.api("GET", f"/wardrobes/{w}/items")["items"] if w else self.all_items()
            data = {"name": a[0], "wardrobe_id": w,
                    "items": [self.outfit_item(find(pool, n, "item")) for n in names(o["items"])]}
            if o.get("body", "male") != "none":
                data |= {"body_id": self.body_id(o.get("body", "male")), "pose_id": o.get("pose", "neutral")}
            return self.outfit_line(self.api("POST", "/outfits/", data)["outfit"])

        def change(a):
            if len(a) < 2:
                raise CtlError("expected <outfit> key=value ...")
            o, data = options(a[1:], "name body pose shared"), {}
            if "name" in o:
                data["name"] = o["name"]
            if "body" in o:
                data["body_id"] = None if o["body"] == "none" else self.body_id(o["body"])
            if "pose" in o:
                data["pose_id"] = o["pose"]
            if "shared" in o:
                data["shared"] = yes(o["shared"])
            return self.put_outfit(self.outfit(a[0]), data)

        def wear(a):
            o, i = take(a, "outfit", "item")
            o, i = self.outfit(o), self.item(i)
            if any(oi["item_id"] == i["_id"] for oi in o["items"]):
                raise CtlError(f"{i['name']} is already in this outfit")
            return self.put_outfit(o, {"items": o["items"] + [self.outfit_item(i)]})

        def strip(a):
            o, i = take(a, "outfit", "item")
            o = self.outfit(o)
            gone = self.worn(o, i)
            if len(o["items"]) == 1:
                raise CtlError("an outfit needs at least one item (outfit delete)")
            return self.put_outfit(o, {"items": [oi for oi in o["items"] if oi is not gone]})

        def layer(a):
            if len(a) < 3:
                raise CtlError("expected <outfit> <item> key=value ...")
            opts = options(a[2:], "tucked into_shoes open visible offset")
            o = self.outfit(a[0])
            entry = self.worn(o, a[1])
            for k, v in opts.items():
                if k == "offset":
                    entry["layer_offset"] = number(v, int)
                else:
                    entry[k] = None if v == "auto" and k in ("tucked", "open") else yes(v)
            return self.put_outfit(o, {"items": o["items"]})

        def save(a):
            o, what, path = take(a, "outfit", "image|model", "path")
            if what not in ("image", "model"):
                raise CtlError("image or model")
            o = self.outfit(o)
            url = o.get("render_url" if what == "image" else "model_url")
            if not url:
                raise CtlError(f"no {what} yet ({self.render_state(o)})")
            data = self.api.send("GET", url)  # presigned: no token
            Path(path).expanduser().write_bytes(data)
            return f"{path} {len(data) // 1024} KB"

        def delete(a):
            self.api("DELETE", f"/outfits/{self.outfit(*take(a, 'outfit'))['_id']}")

        def show(name):
            o = self.outfit(name)
            out = [self.outfit_line(o), f"  id {o['_id']}"]
            if (o.get("render") or {}).get("error"):
                out.append(f"  error: {o['render']['error']}")
            for oi in o["items"]:
                ref = o["item_refs"].get(oi["item_id"])
                flags = [f"{k}={'yes' if oi[k] else 'no'}" for k in ("tucked", "open") if oi.get(k) is not None]
                flags += ["into_shoes=yes"] * bool(oi.get("into_shoes")) + ["hidden"] * (not oi.get("visible", True))
                if oi.get("layer_offset"):
                    flags.append(f"offset={oi['layer_offset']}")
                out.append(f"  - {ref['name']} ({ref.get('subcategory') or '?'}) {' '.join(flags)}".rstrip()
                           if ref else "  - deleted item")
            return "\n".join(out)
        return self.sub(words, dict(new=new, set=change, wear=wear, strip=strip, layer=layer, save=save, delete=delete), show)

    # --- body
    MEASURES = ("chest waist hips underbust belly neck shoulder_width upper_arm forearm wrist arm_length "
                "thigh calf inseam")

    def do_body(self, words):
        def change(a):
            o = options(a, f"gender height weight {self.MEASURES}", "gender height weight")
            data = {"gender": o.pop("gender"), "weight_kg": number(o.pop("weight"))}
            data |= {f"{k}_cm": number(v) for k, v in o.items()}
            return f"body {self.api('POST', '/bodies/me', data)['body']['status']} (wait body)"

        def measure(a):
            o = options(a, "height front side", "height front")
            files = [(k, *photo(o[k])) for k in ("front", "side") if o.get(k)]
            job = self.api("POST", "/bodies/me/measure", form={"height_cm": number(o["height"])}, files=files)["job"]
            job = self.until(180, lambda: self.api("GET", f"/bodies/me/measure/{job['id']}")["job"],
                             lambda j: j["status"] != "queued", "the measurements")
            if job["status"] == "failed":
                raise CtlError(job["error"])
            return " ".join(f"{k.removesuffix('_cm')}={v:g}" for k, v in job["result"].items())

        if not words:
            out = []
            for b in self.bodies():
                out.append(f"{'me' if b['kind'] == 'user' else b['gender']}  {b['status']}  poses {' '.join(b['poses']) or '-'}")
                if b["kind"] == "user":
                    out.append("  " + " ".join(f"{k.removesuffix('_cm')}={v:g}" for k, v in b["measurements_cm"].items()))
                    out += [f"  {n}" for n in [b.get("error"), *b.get("notes", [])] if n]
            return "\n".join(out)
        return self.sub(words, dict(
            set=change, measure=measure,
            restore=lambda a: self.api("POST", "/bodies/me/restore") and None,
            delete=lambda a: self.api("DELETE", "/bodies/me")))

    # --- friends
    def do_friends(self, _):
        who = lambda u: f"{u.get('name') or '-'} <{u.get('email') or '?'}>"
        r = self.api("GET", "/friends/requests")
        return "\n".join([*(who(f) for f in self.api("GET", "/friends/")["friends"]),
                          *(f"asks you: {who(x['user'])}" for x in r["incoming"]),
                          *(f"you asked: {who(x['user'])}" for x in r["outgoing"])]) or "no friends yet"

    def do_friend(self, words):
        def answer(verb):
            def go(a):
                email, = take(a, "email")
                r = find(self.api("GET", "/friends/requests")["incoming"], email, "request from",
                         label=lambda x: x["user"].get("email"))
                self.api("POST", f"/friends/requests/{r['_id']}/{verb}")
            return go

        def add(a):
            email, = take(a, "email")
            return self.api("POST", "/friends/requests", {"email": email})["request"]["status"]

        def remove(a):
            email, = take(a, "email")
            f = find(self.api("GET", "/friends/")["friends"], email, "friend", label=lambda x: x.get("email"))
            self.api("DELETE", f"/friends/{f['_id']}")
        return self.sub(words, dict(add=add, accept=answer("accept"), decline=answer("decline"), remove=remove))

    def do_feed(self, _):
        feed = self.api("GET", "/feed/")
        return "\n".join(f"{(feed['owners'].get(o['owner_id']) or {}).get('name') or '-'}: {o['name']}  "
                         f"{', '.join(r['name'] for r in o['item_refs'].values())}" for o in feed["outfits"]) or "nothing shared"

    # --- waiting
    def until(self, seconds: float, read, done, what: str):
        deadline = time.monotonic() + seconds
        while True:
            value = read()
            if done(value):
                return value
            if time.monotonic() >= deadline:
                raise CtlError(f"{what}: not done after {seconds:g} s")
            time.sleep(self.poll)

    def do_wait(self, words):
        kind = words[0] if words else ""
        named = kind in ("outfit", "item")
        if kind not in ("outfit", "item", "body") or not (1 + named <= len(words) <= 2 + named):
            raise CtlError("expected outfit <o> | item <i> | body, then [seconds]")
        seconds = number(words[1 + named]) if len(words) > 1 + named else 300
        if kind == "outfit":
            oid = self.outfit(words[1])["_id"]
            o = self.until(seconds, lambda: self.api("GET", f"/outfits/{oid}")["outfit"],
                           lambda o: (o.get("render") or {}).get("status") != "queued", words[1])
            if self.render_state(o) == "failed":
                raise CtlError(f"the render failed: {o['render'].get('error')}")
            return self.outfit_line(o)
        if kind == "item":
            iid = self.item(words[1])["_id"]
            i = self.until(seconds, lambda: self.api("GET", f"/items/{iid}")["item"],
                           lambda i: i.get("image_status") in (None, "processed", "failed"), words[1])
            if i.get("image_status") == "failed":
                raise CtlError("the photo couldn't be processed")
            return self.item_line(i)
        body = self.until(seconds, lambda: next((b for b in self.bodies() if b["kind"] == "user"), None),
                          lambda b: b is None or b["status"] != "building", "body")
        if not body or body["status"] == "failed":
            raise CtlError(body["error"] if body else "you have no body yet (body set ...)")
        return f"body {body['status']}"


# ------------------------------------------------------------------ cli

def run_script(ctl: Ctl, lines: list) -> int:
    """Stops at the first error."""
    for n, line in enumerate(lines, 1):
        try:
            out = ctl.run(line)
        except (CtlError, OSError) as e:  # OSError: a local file that can't be read or written
            where = f"error at line {n} ({line.strip()}): " if len(lines) > 1 else "error: "
            print(where + str(e), file=sys.stderr)
            return 1
        except Unreachable as e:
            print(e, file=sys.stderr)
            return 2
        if out:
            print(out, flush=True)
    return 0


def main(argv: list) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # names in any language, also on a Windows pipe
    if not argv or argv[0] in ("-h", "--help"):
        print(HELP)
        return 0
    if argv[0] == "-f":
        if len(argv) != 2:
            print("error: -f <script> (or - for stdin)", file=sys.stderr)
            return 1
        try:
            text = sys.stdin.read() if argv[1] == "-" else Path(argv[1]).read_text(encoding="utf-8-sig")
        except OSError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        lines = text.splitlines()
    else:  # the shell already split the words: quote them again
        lines = [" ".join(f'"{a}"' if re.search(r"\s|^#|^$", a) else a for a in argv)]
    return run_script(Ctl(Api()), lines)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
