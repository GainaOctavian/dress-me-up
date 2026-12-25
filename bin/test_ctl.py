"""Tests of dress-me-up-ctl: `python bin/test_ctl.py` (standard library only).

The CLI runs as a real process against a small fake of the API on a random
local port, with its own data folder: no stack, no database, no account."""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CTL = Path(__file__).with_name("dress-me-up-ctl.py")


class FakeApi(BaseHTTPRequestHandler):
    db, log = {}, []

    @classmethod
    def reset(cls):
        cls.log.clear()
        item = lambda i, name, sub, cat: {
            "_id": i, "name": name, "subcategory": sub, "categories": [cat], "tags": ["cotton"], "colors": [],
            "wardrobe_ids": ["w1"], "image_status": "processed", "owner_id": "u1"}
        cls.db = {
            "items": {i["_id"]: i for i in (item("i1", "Gray shirt", "shirt", "top"), item("i2", "Jeans", "jeans", "bottom"),
                                            item("i3", "Boots", "boots", "shoes"), item("i4", "Jeans black", "jeans", "bottom"))},
            "outfits": {}, "polls": 0,
            "body": None,
        }

    def log_message(self, *_): pass

    def reply(self, code, data=None):
        raw = b"" if data is None else data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def out(self, o):
        base = f"http://127.0.0.1:{self.server.server_port}"
        done = (o.get("render") or {}).get("status") == "done"
        return {**o, "item_refs": {oi["item_id"]: self.db["items"][oi["item_id"]] for oi in o["items"]},
                "render_url": f"{base}/s3/render.webp" if done else None}

    def handle_any(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        db, method = self.db, self.command
        self.log.append((method, self.path, body, self.headers.get("Authorization")))
        if self.path == "/s3/render.webp":
            return self.reply(200, b"webp!")
        if self.path == "/s3/upload":
            return self.reply(204)
        path = self.path.removeprefix("/api/v1")
        if path == "/auth/token":
            return self.reply(200, {"access_token": "T"}) if b"password=s3cret" in body else self.reply(
                401, {"detail": "Invalid credentials."})
        if self.headers.get("Authorization") != "Bearer T":
            return self.reply(401, {"detail": "Not authenticated"})
        data = json.loads(body) if body and self.headers.get("Content-Type") == "application/json" else {}
        w = {"_id": "w1", "name": "Test wardrobe", "roles": {"u1": "owner"}}
        fixed = {
            ("GET", "/users/me"): {"user": {"_id": "u1", "name": "Ana", "email": "ana@test.io", "friend_ids": [], "private_profile": True}},
            ("GET", "/wardrobes/user/me/roles/"): {"wardrobes": [w], "item_counts": {"w1": 4}},
            ("GET", "/items/me"): {"items": list(db["items"].values())},
            ("GET", "/wardrobes/w1/items"): {"items": list(db["items"].values())},
            ("GET", "/outfits/me"): {"outfits": [self.out(o) for o in db["outfits"].values()]},
            ("GET", "/bodies/"): {"bodies": [{"id": "mannequin_male", "kind": "mannequin", "gender": "male", "status": "ready",
                                              "poses": {"neutral": {}, "walk": {}}, "measurements_cm": {}}]
                                  + ([db["body"]] if db["body"] else [])},
            ("GET", "/meta/layering"): {"subcategories": {"jeans": {"category": "bottom", "label": "Jeans", "family": "jeans", "words": ""},
                                                          "mom_jeans": {"category": "bottom", "label": "Mom jeans", "family": "jeans", "words": "high waist"},
                                                          "shirt": {"category": "top", "label": "Shirt"}}},
            ("POST", "/images/upload-url"): {"image_asset_id": "a9", "fields": {"key": "k"}, "max_bytes": 1000,
                                             "url": f"http://127.0.0.1:{self.server.server_port}/s3/upload"},
            ("POST", "/images/a9/uploaded"): {},
            ("GET", "/friends/requests"): {"incoming": [{"_id": "r1", "user": {"_id": "u2", "name": "Bo", "email": "bo@test.io"}}], "outgoing": []},
            ("GET", "/friends/"): {"friends": []},
            ("POST", "/friends/requests/r1/accept"): {"request": {"status": "accepted"}},
        }
        if (method, path) in fixed:
            return self.reply(200, fixed[method, path])
        if (method, path) == ("POST", "/bodies/me"):
            if data["height_cm"] > 205:
                return self.reply(422, {"detail": [{"loc": ["body", "height_cm"], "msg": "Input should be less than or equal to 205"}]})
            db["body"] = {"id": "b1", "kind": "user", "gender": data["gender"], "status": "building", "poses": {}, "measurements_cm": {}}
            return self.reply(202, {"body": db["body"]})
        if (method, path) == ("POST", "/items/"):
            db["items"]["i9"] = {"_id": "i9", "image_status": "processing", **data}
            return self.reply(201, {"item": db["items"]["i9"]})
        if (method, path) == ("POST", "/outfits/"):
            o = {"_id": "o1", "owner_id": "u1", **data, "render": {"status": "queued", "version": 1}}
            db["outfits"]["o1"] = o
            return self.reply(201, {"outfit": self.out(o)})
        m = re.fullmatch(r"/outfits/(\w+)", path)
        if m and m[1] in db["outfits"]:
            o = db["outfits"][m[1]]
            if method == "DELETE":
                del db["outfits"][m[1]]
                return self.reply(204)
            if method == "PUT":
                o.update(data)
            else:  # the second look finds it rendered
                db["polls"] += 1
                if db["polls"] >= 2:
                    o["render"] = {"status": "done", "version": 1}
            return self.reply(200, {"outfit": self.out(o)})
        self.reply(404, {"detail": f"no {method} {path}"})

    do_GET = do_POST = do_PUT = do_DELETE = handle_any


class CtlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeApi)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeApi.reset()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.env = {**os.environ, "DRESS_ME_UP_API": f"http://127.0.0.1:{self.server.server_port}",
                    "DRESS_ME_UP_CTL_DIR": tmp.name, "DRESS_ME_UP_PASSWORD": "s3cret", "NO_PROXY": "127.0.0.1"}
        self.ctl("login", "ana@test.io")

    def ctl(self, *args, script=None, code=0, env=None):
        p = subprocess.run([sys.executable, str(CTL), *(args or ("-f", "-"))], input=script, env=env or self.env,
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return (p.stdout if code == 0 else p.stderr).strip()

    def sent(self, method, path):
        return [json.loads(b) for m, p, b, _ in FakeApi.log if (m, p) == (method, "/api/v1" + path)]

    def test_state_and_lists(self):
        self.assertIn("Ana <ana@test.io>", self.ctl("state"))
        self.assertIn("Test wardrobe (4)", self.ctl("state"))
        self.assertIn("Gray shirt  shirt  photo processed", self.ctl("items", "test wardrobe"))
        self.assertEqual(self.ctl("types", "bott"), "bottom: jeans mom_jeans")
        self.assertEqual(self.ctl("types", "high", "waist"), "bottom: mom_jeans")
        self.assertIn("bottom: jeans+1\ntop: shirt\n3 types", self.ctl("types"))
        self.assertEqual(self.ctl("types", "zzz"), "no type matches 'zzz'")

    def test_outfit_from_a_script(self):
        out = self.ctl(script=f'''# dress it, change it, wait, download
outfit new "Friday office" items="gray shirt,Jeans" wardrobe=Test body=male pose=walk
outfit wear friday boots
outfit layer friday "Gray shirt" tucked=no offset=1

wait outfit friday
outfit save friday image "{self.dir / 'my render.webp'}"
outfit friday
''')
        self.assertEqual((self.dir / "my render.webp").read_bytes(), b"webp!")
        self.assertIn("male/walk  done", out)
        self.assertIn("- Gray shirt (shirt) tucked=no offset=1", out)
        made, = self.sent("POST", "/outfits/")
        self.assertEqual((made["body_id"], made["pose_id"], [i["item_id"] for i in made["items"]]),
                         ("mannequin_male", "walk", ["i1", "i2"]))  # exact "Jeans" wins over "Jeans black"
        download = [a for m, p, _, a in FakeApi.log if p == "/s3/render.webp"]
        self.assertEqual(download, [None], "the token must not go to storage")

    def test_free_canvas_and_strip(self):
        self.ctl("outfit", "new", "A", "items=Boots,Jeans")
        self.ctl("outfit", "set", "A", "body=none")
        self.assertEqual(self.sent("PUT", "/outfits/o1")[-1], {"body_id": None})
        self.ctl("outfit", "strip", "A", "Boots")
        self.assertIn("at least one item", self.ctl("outfit", "strip", "A", "Jeans", code=1))
        self.assertIn("no image yet", self.ctl("outfit", "save", "A", "image", "x.webp", code=1))
        self.ctl("wait", "outfit", "A")
        self.ctl("outfit", "save", "A", "image", str(self.dir / "no" / "folder.webp"), code=1)
        self.ctl("outfit", "delete", "A")
        self.assertEqual(self.ctl("outfits"), "no outfits")

    def test_item_with_photo(self):
        (self.dir / "tee.jpg").write_bytes(b"JPEGDATA")
        self.ctl("item", "new", "White tee", f"photo={self.dir / 'tee.jpg'}", "wardrobe=Test wardrobe", "type=shirt", "tags=cotton,plain")
        upload = next(b for m, p, b, _ in FakeApi.log if p == "/s3/upload")
        self.assertIn(b"JPEGDATA", upload)
        self.assertLess(upload.index(b'name="key"'), upload.index(b'name="file"'))
        made, = self.sent("POST", "/items/")
        self.assertEqual(made, {"name": "White tee", "subcategory": "shirt", "categories": ["top"], "tags": ["cotton", "plain"],
                                "image_asset_id": "a9", "wardrobe_ids": ["w1"]})
        (self.dir / "big.png").write_bytes(b"x" * 1001)
        self.assertIn("too large", self.ctl("item", "set", "Boots", f"photo={self.dir / 'big.png'}", code=1))
        self.assertIn("no file", self.ctl("item", "set", "Boots", "photo=nope.jpg", code=1))

    def test_body_and_friends(self):
        self.assertIn("building", self.ctl("body", "set", "gender=female", "height=168", "weight=60", "upper_arm=27.5"))
        self.assertEqual(self.sent("POST", "/bodies/me"), [{"gender": "female", "weight_kg": 60, "height_cm": 168, "upper_arm_cm": 27.5}])
        self.assertIn("height_cm: Input should be less", self.ctl("body", "set", "gender=male", "height=300", "weight=80", code=1))
        self.assertEqual(self.ctl("friend", "accept", "bo@test.io"), "ok")

    def test_errors_stop_the_script(self):
        err = self.ctl(script="state\noutfit set Nope pose=walk\nwardrobes\n", code=1)
        self.assertEqual(err, "error at line 2 (outfit set Nope pose=walk): no outfit 'Nope'")
        self.assertIn("2 items match 'je'", self.ctl("item", "je", code=1))
        for bad in (["fly"], ["outfit", "new", "A"], ["outfit", "new", "A", "colour=red"], ["item", "set", "Boots"],
                    ["wait", "outfit"], ["body", "set", "gender=male", "height=tall", "weight=80"], ["outfit"]):
            self.ctl(*bad, code=1)
        self.assertIn("quote", self.ctl(script='outfit "Friday\n', code=1))

    def test_login_and_exit_codes(self):
        self.assertIn("Invalid credentials", self.ctl("login", "ana@test.io", code=1, env={**self.env, "DRESS_ME_UP_PASSWORD": "x"}))
        self.ctl("logout")
        self.assertIn("login <email>", self.ctl("state", code=1))
        self.assertNotIn("T", json.loads((self.dir / "ctl.json").read_text()).values())
        self.assertIn("can't reach", self.ctl("state", code=2, env={**self.env, "DRESS_ME_UP_API": "http://127.0.0.1:9"}))

    def test_token_stays_with_its_server(self):
        other = {**self.env, "DRESS_ME_UP_API": f"http://localhost:{self.server.server_port}"}
        self.ctl("state", code=1, env=other)
        self.assertIsNone(FakeApi.log[-1][3])

    def test_help_and_skill_list_every_command(self):
        source, help_text = CTL.read_text(encoding="utf-8"), self.ctl("help")
        skill = (CTL.parent.parent / ".claude/skills/dress-me-up/SKILL.md").read_text(encoding="utf-8")
        for word in re.findall(r"def do_(\w+)", source):
            self.assertRegex(help_text, rf"(?m)^{word}\b")
            self.assertRegex(skill, rf"\b{word}\b")


if __name__ == "__main__":
    unittest.main()
