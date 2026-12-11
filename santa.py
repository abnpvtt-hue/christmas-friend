#!/usr/bin/env python3
"""Christmas Friend (Secret Santa).

Local:   python santa.py            (friends on the same Wi-Fi scan the QR code)
Online:  any Python web host that runs WSGI apps, using `application` below
         (set HOST_PIN so only you can start or reset the draw).
"""
import base64, hashlib, io, json, os, random, re, secrets, socket, sys, threading, uuid

PORT = int(os.environ.get("PORT", "8000"))
BUDGET = os.environ.get("BUDGET", "€10 – €15")
HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(HERE, "config.json")
CONFIG = {}
if os.path.exists(CONFIG_FILE):
    with open(CONFIG_FILE, encoding="utf-8") as f:
        CONFIG = json.load(f)
HOST_PIN = str(os.environ.get("HOST_PIN") or CONFIG.get("host_pin") or "").strip()
BUDGET = os.environ.get("BUDGET") or CONFIG.get("budget") or BUDGET
DATA_FILE = os.path.join(HERE, "data.json")
PHOTO_DIR = os.path.join(HERE, "photos")
STATIC_DIR = os.path.join(HERE, "static")
os.makedirs(PHOTO_DIR, exist_ok=True)
LOCK = threading.Lock()

try:
    import segno
except ImportError:
    segno = None


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packet is sent; just picks the LAN interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


LAN_URL = f"http://{lan_ip()}:{PORT}/"


def load():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {"participants": [], "started": False}


def save(d):
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DATA_FILE)


DATA = load()


def derangement(ids):
    """Random assignment where nobody gets themselves."""
    while True:
        t = ids[:]
        random.shuffle(t)
        if all(a != b for a, b in zip(ids, t)):
            return dict(zip(ids, t))


def public(p):
    return {"id": p["id"], "name": p["name"], "desc": p["desc"],
            "photo": f"photos/{p['id']}.jpg?v={p.get('v', 0)}" if p.get("hasPhoto") else None,
            "drawn": bool(p.get("drawn")), "hasPin": bool(p.get("pin_hash")),
            "locked": p.get("fails", 0) >= MAX_TRIES}


MAX_TRIES = 5
PIN_RE = re.compile(r"\d{4,8}")


def hash_pin(pin, salt=None):
    salt = salt or secrets.token_hex(8)
    return salt, hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 100_000).hex()


def set_pin(p, pin):
    p["pin_salt"], p["pin_hash"] = hash_pin(pin)
    p["fails"] = 0


def check_pin(p, pin):
    return secrets.compare_digest(hash_pin(pin, p["pin_salt"])[1], p["pin_hash"])


def find(pid):
    return next((p for p in DATA["participants"] if p["id"] == pid), None)


class Req:
    def __init__(self, env):
        self.env = env
        self.method = env["REQUEST_METHOD"]
        self.path = env.get("PATH_INFO", "/") or "/"

    def base_url(self):
        host = self.env.get("HTTP_HOST", "")
        if not host or host.split(":")[0] in ("localhost", "127.0.0.1"):
            return LAN_URL
        proto = self.env.get("HTTP_X_FORWARDED_PROTO") or self.env.get("wsgi.url_scheme", "http")
        return f"{proto.split(',')[0].strip()}://{host}{self.env.get('SCRIPT_NAME', '')}/"

    def is_host(self):
        if HOST_PIN:
            return secrets.compare_digest(self.env.get("HTTP_X_HOST_PIN", "").strip(), HOST_PIN)
        return self.env.get("REMOTE_ADDR") in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    def body(self):
        try:
            n = int(self.env.get("CONTENT_LENGTH") or 0)
        except ValueError:
            return None
        if n > 15_000_000:
            return None
        try:
            return json.loads(self.env["wsgi.input"].read(n) or b"{}")
        except ValueError:
            return None


def resp(code, body, ctype="application/json", headers=None):
    if isinstance(body, (dict, list)):
        body = json.dumps(body, ensure_ascii=False)
    if isinstance(body, str):
        body = body.encode("utf-8")
    h = [("Content-Type", ctype), ("Content-Length", str(len(body))), ("Cache-Control", "no-store")]
    h += list((headers or {}).items())
    status = {200: "200 OK", 400: "400 Bad Request", 403: "403 Forbidden", 404: "404 Not Found", 500: "500 Error"}[code]
    return status, h, body


def err(msg, code=400):
    return resp(code, {"error": msg})


def save_photo(p, data_url):
    if not data_url:
        return True
    m = re.fullmatch(r"data:image/[a-z+]+;base64,(.+)", str(data_url), re.S)
    if not m:
        return False
    try:
        raw = base64.b64decode(m.group(1), validate=True)
    except ValueError:
        return False
    with open(os.path.join(PHOTO_DIR, p["id"] + ".jpg"), "wb") as f:
        f.write(raw)
    p["hasPhoto"] = True
    p["v"] = p.get("v", 0) + 1
    return True


def handle(r):
    path = r.path
    if r.method == "GET":
        if path in ("/", "/index.html"):
            with open(os.path.join(STATIC_DIR, "index.html"), "rb") as f:
                return resp(200, f.read(), "text/html; charset=utf-8")
        if path == "/api/state":
            with LOCK:
                return resp(200, {"participants": [public(p) for p in DATA["participants"]],
                                  "started": DATA["started"], "isHost": r.is_host(), "needPin": bool(HOST_PIN),
                                  "budget": BUDGET, "url": r.base_url()})
        if path == "/qr.svg":
            if not segno:
                return err("QR library missing: run  pip install segno", 500)
            buf = io.BytesIO()
            segno.make(r.base_url(), error="m").save(buf, kind="svg", scale=8, border=2, dark="#7a1020")
            return resp(200, buf.getvalue(), "image/svg+xml")
        m = re.fullmatch(r"/photos/([0-9a-f]{12})\.jpg", path)
        if m and os.path.exists(os.path.join(PHOTO_DIR, m.group(1) + ".jpg")):
            with open(os.path.join(PHOTO_DIR, m.group(1) + ".jpg"), "rb") as f:
                return resp(200, f.read(), "image/jpeg")
        return err("Not found", 404)

    if r.method != "POST":
        return err("Not found", 404)
    b = r.body()
    if b is None:
        return err("Bad request")
    with LOCK:
        if path == "/api/participants":
            if DATA["started"]:
                return err("The draw has already started, so nobody new can join. Ask the host to reset it.")
            name = str(b.get("name", "")).strip()[:40]
            desc = str(b.get("desc", "")).strip()[:300]
            if not name:
                return err("Please enter a name.")
            if any(p["name"].lower() == name.lower() for p in DATA["participants"]):
                return err(f"{name} is already on the list.")
            if len(DATA["participants"]) >= 100:
                return err("The list is full.")
            pin = str(b.get("pin", "")).strip()
            if not PIN_RE.fullmatch(pin):
                return err("Choose a secret PIN of 4 to 8 digits. You'll need it to draw.")
            p = {"id": uuid.uuid4().hex[:12], "name": name, "desc": desc, "hasPhoto": False}
            set_pin(p, pin)
            if not save_photo(p, b.get("photo")):
                return err("That photo could not be read. Try another one.")
            DATA["participants"].append(p)
            save(DATA)
            return resp(200, public(p))

        if path == "/api/draw":
            if not DATA["started"]:
                return err("The draw hasn't started yet. Wait for the host to start it.")
            p = find(str(b.get("id")))
            if not p:
                return err("Unknown person.")
            pin = str(b.get("pin", "")).strip()
            if not p.get("pin_hash"):
                # PIN was reset by the host (or never set): this tap chooses a new one
                if not PIN_RE.fullmatch(pin):
                    return err("Choose a new secret PIN of 4 to 8 digits.")
                set_pin(p, pin)
            else:
                if p.get("fails", 0) >= MAX_TRIES:
                    return err(f"Too many wrong PINs for {p['name']}. Ask the host to reset the PIN.")
                if not check_pin(p, pin):
                    p["fails"] = p.get("fails", 0) + 1
                    save(DATA)
                    left = MAX_TRIES - p["fails"]
                    return err(f"Wrong PIN. {left} {'try' if left == 1 else 'tries'} left." if left else f"Wrong PIN. {p['name']} is now locked; ask the host to reset the PIN.")
                p["fails"] = 0
            p["drawn"] = True
            save(DATA)
            target = find(DATA["assign"][p["id"]])
            return resp(200, {"you": p["name"], "friend": public(target)})

        if path == "/api/hostcheck":
            return resp(200, {"ok": r.is_host()})

        # ---- host-only actions ----
        if not r.is_host():
            return err("Only the host can do that." + (" Enter the host PIN in the Host tab." if HOST_PIN else ""), 403)
        if path == "/api/start":
            ps = DATA["participants"]
            if len(ps) < 3:
                return err("Add at least 3 people before starting the draw.")
            DATA["assign"] = derangement([p["id"] for p in ps])
            DATA["started"] = True
            for p in ps:
                p.pop("drawn", None)
            save(DATA)
            return resp(200, {"ok": True})
        if path == "/api/reset":
            DATA["started"] = False
            DATA.pop("assign", None)
            for p in DATA["participants"]:
                p.pop("drawn", None)
            save(DATA)
            return resp(200, {"ok": True})
        m = re.fullmatch(r"/api/participants/([0-9a-f]{12})/(delete|resetpin)", path)
        if m:
            p = find(m.group(1))
            if not p:
                return err("Unknown person.")
            if m.group(2) == "resetpin":
                for k in ("pin_salt", "pin_hash", "fails"):
                    p.pop(k, None)
                save(DATA)
                return resp(200, {"ok": True})
            if DATA["started"]:
                return err("Reset the draw before removing people.")
            DATA["participants"].remove(p)
            try:
                os.remove(os.path.join(PHOTO_DIR, p["id"] + ".jpg"))
            except OSError:
                pass
            save(DATA)
            return resp(200, {"ok": True})
    return err("Not found", 404)


def application(environ, start_response):
    """WSGI entry point (used by web hosts such as PythonAnywhere)."""
    status, headers, body = handle(Req(environ))
    start_response(status, headers)
    return [body]


def main():
    from socketserver import ThreadingMixIn
    from wsgiref.simple_server import WSGIServer, WSGIRequestHandler, make_server

    class Server(ThreadingMixIn, WSGIServer):
        daemon_threads = True

    class Quiet(WSGIRequestHandler):
        def log_message(self, *a):
            pass

    srv = make_server("0.0.0.0", PORT, application, server_class=Server, handler_class=Quiet)
    print("\n  🎄  Christmas Friend is running!\n")
    print(f"  On this computer (host controls):  http://localhost:{PORT}/")
    print(f"  Friends' phones (same Wi-Fi):      {LAN_URL}\n")
    if segno:
        print("  Scan this with a phone camera (or open the Host tab for a bigger one):\n")
        try:
            segno.make(LAN_URL, error="l").terminal(compact=True)
        except Exception:
            print("  (Open the page on this computer to see a big QR code.)")
    else:
        print("  Tip: run  pip install segno  to get a QR code.")
    print("\n  Press Ctrl+C to stop.\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n  Bye! Merry Christmas 🎁")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    main()
