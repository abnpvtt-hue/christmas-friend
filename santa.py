#!/usr/bin/env python3
"""Christmas 2026 @Dortmund - Secret Santa (Christmas friend) draw.

Local:   python santa.py            (friends on the same Wi-Fi scan the QR code)
Online:  any Python web host that runs WSGI apps, using `application` below
         (set HOST_PIN so only you can start or reset the draw).
"""
import base64, hashlib, io, time, json, os, random, re, secrets, socket, sys, threading, uuid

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
# Friends can only see their Christmas friend from this moment on ("off" disables the lock)
OPEN_AT = str(os.environ.get("OPEN_AT") or CONFIG.get("open_at") or "2026-12-20T00:00:00+01:00").strip()
if OPEN_AT.lower() in ("", "off", "none", "0"):
    OPEN_TS = None
else:
    from datetime import datetime
    _open = datetime.fromisoformat(OPEN_AT)
    OPEN_TS = _open.timestamp()
    OPEN_LABEL = f"{_open.day} {_open.strftime('%B')}"
# Wish cards open at this moment ("off" = always open)
CARDS_AT = str(os.environ.get("CARDS_AT") or CONFIG.get("cards_at") or "2026-12-25T00:00:00+01:00").strip()
if CARDS_AT.lower() in ("", "off", "none", "0"):
    CARDS_TS = None
else:
    from datetime import datetime
    _cards = datetime.fromisoformat(CARDS_AT)
    CARDS_TS = _cards.timestamp()
    CARDS_LABEL = f"{_cards.day} {_cards.strftime('%B')}"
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


def verify_pin(p, pin):
    """Check (or, after a host reset, set) a person's PIN. Returns an error text, or None if OK."""
    pin = str(pin or "").strip()
    if not p.get("pin_hash"):
        # PIN was reset by the host (or never set): this tap chooses a new one
        if not PIN_RE.fullmatch(pin):
            return "Choose a new secret PIN of 4 to 8 digits."
        set_pin(p, pin)
        save(DATA)
        return None
    if p.get("fails", 0) >= MAX_TRIES:
        return f"Too many wrong PINs for {p['name']}. Ask the host to reset the PIN."
    if not check_pin(p, pin):
        p["fails"] = p.get("fails", 0) + 1
        save(DATA)
        left = MAX_TRIES - p["fails"]
        return (f"Wrong PIN. {left} {'try' if left == 1 else 'tries'} left." if left
                else f"Wrong PIN. {p['name']} is now locked; ask the host to reset the PIN.")
    p["fails"] = 0
    return None


SCENES = {"snow", "sleigh", "tree", "candy", "gifts", "globe"}
GREETINGS = ["Frohe Weihnachten!", "Fröhliche Weihnachten!", "Frohes Fest!", "Schöne Feiertage!",
             "Besinnliche Weihnachten!", "Frohe Weihnachten und ein gutes neues Jahr!", "Guten Rutsch!",
             "Ho ho ho!"]
MAX_WORDS = 200


QUIZ_PER_PLAYER = 20
QUIZ = [  # (question, options, index of the right answer); every player gets a random 20 of these 100. Kerala and Bible questions are in Malayalam.
    ("On which day do German children put out their boots for Nikolaus?", ["1 December", "6 December", "24 December", "6 January"], 1),
    ("When are presents usually opened in Germany?", ["Christmas Eve (24 Dec)", "Christmas Day (25 Dec)", "New Year's Eve", "6 January"], 0),
    ("Who brings the presents in many German homes, especially in the south and west?", ["The Christkind", "Father Frost", "The Easter Bunny", "Befana"], 0),
    ("Who is Nikolaus's grumpy helper in German tradition?", ["Knecht Ruprecht", "Rudolph", "Hans Sachs", "Max und Moritz"], 0),
    ("What does \"Glühwein\" mean word for word?", ["Glowing wine", "Sweet wine", "Winter wine", "Spiced juice"], 0),
    ("Which city is the home of the famous Christmas Stollen?", ["Munich", "Dresden", "Hamburg", "Bonn"], 1),
    ("Which German city is famous for its Christkindlesmarkt and Lebkuchen?", ["Hamburg", "Cologne", "Nuremberg", "Dortmund"], 2),
    ("What is the Dortmund Christmas market famous for?", ["A giant Christmas tree made of many spruce trees", "An ice palace", "Market stalls on boats", "A ski slope"], 0),
    ("How many candles are on a traditional Advent wreath?", ["3", "4", "6", "24"], 1),
    ("The song \"O Tannenbaum\" is about a...", ["Snowman", "Fir tree", "Reindeer", "Bell"], 1),
    ("Which days are public holidays for Christmas in Germany?", ["Only 24 December", "25 and 26 December", "24 to 31 December", "Only 6 January"], 1),
    ("Where did the tradition of the decorated Christmas tree begin?", ["Germany", "USA", "Italy", "Finland"], 0),
    ("What is Christmas Eve called in German?", ["Nikolaustag", "Fasching", "Silvester", "Heiligabend"], 3),
    ("What are \"Plätzchen\"?", ["Christmas cookies", "Carol singers", "Wrapping paper", "Candles"], 0),
    ("What is a \"Feuerzangenbowle\"?", ["A punch with a burning rum-soaked sugar loaf", "A cake shaped like a log", "A Christmas card", "A wooden toy train"], 0),
    ("A classic, simple Christmas Eve dinner in many German homes is...", ["Tacos", "Pizza", "Sausages with potato salad", "Sushi"], 2),
    ("Which bird is a traditional German Christmas Day roast?", ["Pigeon", "Ostrich", "Chicken", "Goose"], 3),
    ("On which date is Dreikönigstag (Epiphany)?", ["26 December", "1 January", "6 January", "2 February"], 2),
    ("The Erzgebirge region is famous for which Christmas craft?", ["Chocolate figures", "Glass baubles", "Wooden nutcrackers and incense smokers", "Paper stars"], 2),
    ("What is a \"Schwibbogen\"?", ["An arch-shaped candle holder for the window", "A sledge", "A Christmas song", "A sweet bread"], 0),
    ("The Advent calendar tradition comes from which country?", ["France", "Germany", "Spain", "Norway"], 1),
    ("In which year was \"Stille Nacht\" first sung?", ["1718", "1618", "1818", "1918"], 2),
    ("The song \"Leise rieselt der Schnee\" is about...", ["A shining star", "Quietly falling snow", "A loud bell", "A Christmas goose"], 1),
    ("What is \"Silvester\" in Germany?", ["A Christmas cake", "Christmas Eve", "New Year's Eve", "St Nicholas Day"], 2),
    ("Cologne's main Christmas market stands next to which famous building?", ["Cologne Cathedral", "Brandenburg Gate", "The Reichstag", "Neuschwanstein Castle"], 0),
    ("What is \"Lametta\"?", ["A wooden angel", "A hot drink", "A Christmas biscuit", "Tinsel for the Christmas tree"], 3),
    ("About how tall is Dortmund's giant Christmas tree?", ["About 5 metres", "About 100 metres", "About 10 metres", "About 45 metres"], 3),
    ("What is a \"Krippe\"?", ["A nativity crib", "A candle", "A Christmas market stall", "A sleigh"], 0),
    ("What is a \"Bunter Teller\"?", ["A plate of sweets, nuts and cookies", "A painted Christmas plate on the wall", "A colourful tablecloth", "A Christmas board game"], 0),
    ("What is the German word for Christmas market?", ["Wochenmarkt", "Supermarkt", "Flohmarkt", "Weihnachtsmarkt"], 3),
    ("1883-ൽ ഇന്ത്യയിലെ ആദ്യത്തെ ക്രിസ്മസ് കേക്ക് ഉണ്ടാക്കിയത് കേരളത്തിലെ ഏത് പട്ടണത്തിലാണെന്ന് പറയപ്പെടുന്നു?", ["തലശ്ശേരി", "കൊച്ചി", "ആലപ്പുഴ", "മൂന്നാർ"], 0),
    ("AD 52-ൽ കേരളത്തിൽ എത്തിയതായി വിശ്വസിക്കപ്പെടുന്ന അപ്പോസ്തലൻ ആര്?", ["വിശുദ്ധ പത്രോസ്", "മാർ തോമാശ്ലീഹാ", "വിശുദ്ധ പൗലോസ്", "വിശുദ്ധ യോഹന്നാൻ"], 1),
    ("ക്രിസ്മസിന് കേരളത്തിലെ കുടുംബങ്ങൾ ഒരുക്കുന്ന തിരുപ്പിറവി രംഗത്തിന്റെ പേര് എന്ത്?", ["പുൽക്കൂട്", "പൂക്കളം", "ചെണ്ട", "കോലം"], 0),
    ("ക്രിസ്മസിന് കേരളത്തിലെ വീടുകളുടെ മുന്നിൽ എന്താണ് തൂക്കുന്നത്?", ["വലിയ നക്ഷത്ര വിളക്ക്", "മത്തങ്ങ", "മുളക് മാല", "പട്ടം"], 0),
    ("കേരളത്തിൽ സാന്താക്ലോസിനെ സാധാരണ എന്താണ് വിളിക്കുന്നത്?", ["ക്രിസ്മസ് പാപ്പ", "രാജ സാന്താ", "ദാദാ നോയൽ", "ഭായി ക്ലോസ്"], 0),
    ("കേരളത്തിലെ ക്രിസ്മസ് പ്രഭാതത്തിലെ പ്രശസ്തമായ പ്രാതൽ ഏത്?", ["അപ്പവും സ്റ്റൂവും", "ഇഡ്ഡലിയും സാമ്പാറും", "പുട്ടും പഴവും", "ദോശയും ചട്ണിയും"], 0),
    ("കേരളത്തിൽ ക്രിസ്മസിന് ഏറ്റവും പ്രിയപ്പെട്ട കേക്ക് ഏത്?", ["ചീസ് കേക്ക്", "പ്ലം കേക്ക്", "ബ്ലാക്ക് ഫോറസ്റ്റ് കേക്ക്", "ക്യാരറ്റ് കേക്ക്"], 1),
    ("ക്രിസ്മസിന് പല കേരള കുടുംബങ്ങളും വീട്ടിൽ ഉണ്ടാക്കുന്ന പാനീയം ഏത്?", ["ലസ്സി", "വീട്ടിലുണ്ടാക്കുന്ന മുന്തിരി വൈൻ", "ചായ ലാറ്റെ", "ഇളനീർ"], 1),
    ("പല കേരള ക്രൈസ്തവരും ക്രിസ്മസിന് മുമ്പ് നോമ്പ് നോക്കുന്നു. ഈ നോമ്പ് എത്ര ദിവസമാണ്?", ["7 ദിവസം", "12 ദിവസം", "25 ദിവസം", "40 ദിവസം"], 2),
    ("\"Christmas greetings\" മലയാളത്തിൽ എങ്ങനെ പറയും?", ["ക്രിസ്മസ് ആശംസകൾ", "ക്രിസ്മസ് മുബാറക്", "ക്രിസ്മസ് വണക്കം", "ക്രിസ്മസ് ബധായി"], 0),
    ("ക്രിസ്മസ് രാത്രികളിൽ വീടുകൾ തോറും പാട്ടുപാടി പോകുന്ന സംഘത്തെ എന്ത് വിളിക്കുന്നു?", ["ഒപ്പന സംഘം", "തിരുവാതിര സംഘം", "കരോൾ സംഘം", "ചെണ്ടമേളം"], 2),
    ("ക്രിസ്മസ് രാവിലെ പ്രത്യേക കുർബാന സാധാരണ എപ്പോഴാണ്?", ["വൈകുന്നേരം 4 മണിക്ക്", "അർദ്ധരാത്രി", "ഉച്ചയ്ക്ക്", "പിറ്റേന്ന് രാത്രി"], 1),
    ("കേരള ക്രിസ്മസ് വിരുന്നിലെ പ്രശസ്തമായ ബീഫ് വിഭവം ഏത്?", ["ബട്ടർ ചിക്കൻ", "പനീർ ടിക്ക", "ബീഫ് ഉലർത്തിയത്", "ചോലെ ബട്ടൂര"], 2),
    ("കുട്ടനാട്ടിലെ ക്രിസ്മസ് വിരുന്നിൽ പ്രശസ്തമായ വിഭവം ഏത്?", ["താറാവ് റോസ്റ്റ്", "മട്ടൺ ബിരിയാണി", "ഫിഷ് ആൻഡ് ചിപ്സ്", "പാവ് ഭാജി"], 0),
    ("അപ്പം ഉണ്ടാക്കാൻ പ്രധാനമായും ഉപയോഗിക്കുന്ന മാവ് ഏത്?", ["അരിമാവ്", "ഗോതമ്പ് മാവ്", "കടലമാവ്", "റാഗി മാവ്"], 0),
    ("1883-ൽ തലശ്ശേരിയിൽ ആദ്യത്തെ ക്രിസ്മസ് കേക്ക് ഉണ്ടാക്കിയ ബേക്കർ ആര്?", ["മാമ്പള്ളി ബാപ്പു", "കുഞ്ഞാലി മരക്കാർ", "രാജാ രവിവർമ്മ", "ഇട്ടി അച്യുതൻ"], 0),
    ("കേരളത്തിലെ സുറിയാനി ക്രിസ്ത്യാനികളെ പരമ്പരാഗതമായി എന്ത് വിളിക്കുന്നു?", ["നമ്പൂതിരിമാർ", "നസ്രാണികൾ", "മാപ്പിളമാർ", "ചെട്ടിമാർ"], 1),
    ("മാർ തോമാശ്ലീഹാ കേരളത്തിൽ വന്നിറങ്ങിയതായി വിശ്വസിക്കപ്പെടുന്ന സ്ഥലം?", ["വയനാട്", "കൊടുങ്ങല്ലൂർ (മുസിരിസ്)", "കോവളം", "മൂന്നാർ"], 1),
    ("യേശുവിന്റെ ജനനത്തെ മലയാളത്തിൽ എന്ത് പറയുന്നു?", ["പെന്തക്കുസ്ത", "ഉയിർപ്പ്", "ഓണം", "തിരുപ്പിറവി"], 3),
    ("ക്രിസ്മസിന് മുമ്പുള്ള 25 നോമ്പ് തുടങ്ങുന്നത് എന്നാണ്?", ["ഡിസംബർ 15", "ഡിസംബർ 1", "നവംബർ 1", "ജനുവരി 1"], 1),
    ("പ്ലം കേക്കിനുള്ള ഉണക്കപ്പഴങ്ങൾ ആഴ്ചകൾക്ക് മുമ്പേ എന്തിലാണ് കുതിർക്കുന്നത്?", ["റം അല്ലെങ്കിൽ വൈൻ", "പാൽ", "തൈര്", "തേങ്ങാവെള്ളം"], 0),
    ("നക്ഷത്ര വിളക്ക് പരമ്പരാഗതമായി ഉണ്ടാക്കുന്നത് എന്തുകൊണ്ട്?", ["മുളയും വർണ്ണക്കടലാസും", "ഇരുമ്പും ഗ്ലാസും", "മരവും തുണിയും", "പ്ലാസ്റ്റിക് മാത്രം"], 0),
    ("ക്രിസ്മസിന് ഉണ്ടാക്കുന്ന, പൂവിന്റെ ആകൃതിയുള്ള മൊരിഞ്ഞ പലഹാരം?", ["ഉണ്ണിയപ്പം", "അച്ചപ്പം", "പഴംപൊരി", "ലഡ്ഡു"], 1),
    ("ക്രിസ്മസ് വരുന്നത് ഏത് മലയാള മാസത്തിലാണ്?", ["ധനു", "കർക്കടകം", "ചിങ്ങം", "മേടം"], 0),
    ("ആവിയിൽ വേവിക്കുന്ന, മധുരമുള്ള വട്ടത്തിലുള്ള അരിക്കേക്ക്?", ["ദോശ", "ഇടിയപ്പം", "പുട്ട്", "വട്ടയപ്പം"], 3),
    ("മാർ തോമാശ്ലീഹായുടെ പ്രശസ്തമായ മലമുകളിലെ തീർത്ഥാടന കേന്ദ്രം?", ["ഗുരുവായൂർ", "ശബരിമല", "മലയാറ്റൂർ", "പൊന്മുടി"], 2),
    ("അപ്പത്തിനൊപ്പം കഴിക്കുന്ന സ്റ്റൂവിന് ക്രീമി രുചി നൽകുന്നത് എന്ത്?", ["ചീസ്", "തൈര്", "തേങ്ങാപ്പാൽ", "തക്കാളി"], 2),
    ("പുൽക്കൂട് പരമ്പരാഗതമായി ഉണ്ടാക്കുന്നത് എന്തുകൊണ്ട്?", ["ഗ്ലാസും ഇരുമ്പും", "വൈക്കോലും മുളയും", "ഇഷ്ടികയും സിമന്റും", "മണലും കല്ലും"], 1),
    ("പുതുവത്സര രാവിൽ ഫോർട്ട് കൊച്ചിയിൽ കത്തിക്കുന്ന വലിയ രൂപം?", ["പപ്പാഞ്ഞി", "തെയ്യം", "മഹാബലി", "രാവണൻ"], 0),
    ("ക്രിസ്മസ് അവധിക്ക് മുമ്പ് കേരളത്തിലെ സ്കൂളുകളിൽ സാധാരണ നടക്കുന്നത്?", ["വാർഷിക പരീക്ഷ", "ക്രിസ്മസ് പരീക്ഷ", "പ്രവേശന പരീക്ഷ", "ഓണപ്പരീക്ഷ"], 1),
    ("യേശു ജനിച്ചത് ഏത് പട്ടണത്തിലാണ്? (മത്തായി 2:1, ലൂക്കാ 2:4-7)", ["നസറത്ത്", "ജറുസലേം", "ബേത്ലഹേം", "ജെറീക്കോ"], 2),
    ("യേശുവിന്റെ അമ്മയുടെ പേര് എന്ത്? (ലൂക്കാ 1:27)", ["മറിയം", "മാർത്ത", "എലിസബത്ത്", "സാറാ"], 0),
    ("മറിയത്തിന് ഒരു മകൻ ജനിക്കുമെന്ന് അറിയിച്ച ദൂതൻ ആര്? (ലൂക്കാ 1:26-31)", ["മിഖായേൽ", "ഗബ്രിയേൽ", "റഫായേൽ", "ഊറിയേൽ"], 1),
    ("ജനിച്ച ശേഷം ഉണ്ണിയേശുവിനെ എവിടെയാണ് കിടത്തിയത്? (ലൂക്കാ 2:7)", ["തൊട്ടിലിൽ", "പുൽത്തൊട്ടിയിൽ", "കുട്ടയിൽ", "വള്ളത്തിൽ"], 1),
    ("യേശുവിനെ പുൽത്തൊട്ടിയിൽ കിടത്തിയത് എന്തുകൊണ്ട്? (ലൂക്കാ 2:7)", ["അവിടെ കൂടുതൽ ചൂട് ഉണ്ടായിരുന്നതുകൊണ്ട്", "സത്രത്തിൽ അവർക്ക് സ്ഥലം ഇല്ലാതിരുന്നതുകൊണ്ട്", "ഇടയന്മാർ ആവശ്യപ്പെട്ടതുകൊണ്ട്", "അതായിരുന്നു ആചാരം"], 1),
    ("യേശുവിന്റെ ജനനവാർത്ത ദൂതന്മാരിൽ നിന്ന് ആദ്യം കേട്ടത് ആര്? (ലൂക്കാ 2:8-11)", ["മീൻപിടുത്തക്കാർ", "ഇടയന്മാർ", "പടയാളികൾ", "പുരോഹിതന്മാർ"], 1),
    ("യേശുവിനെ കണ്ടെത്താൻ ജ്ഞാനികൾ എന്തിനെയാണ് പിന്തുടർന്നത്? (മത്തായി 2:2, 2:9)", ["ഒരു നദി", "ഒരു നക്ഷത്രം", "ഒരു വാൽനക്ഷത്രം", "ഒരു ഭൂപടം"], 1),
    ("ജ്ഞാനികൾ കൊണ്ടുവന്ന കാഴ്ചകൾ ഏവ? (മത്തായി 2:11)", ["പൊന്ന്, കുന്തിരിക്കം, മീറ", "അപ്പം, വീഞ്ഞ്, എണ്ണ", "വെള്ളി, പട്ട്, സുഗന്ധദ്രവ്യങ്ങൾ", "ആട്ടിൻകുട്ടി, കമ്പിളി, പാൽ"], 0),
    ("ഉണ്ണിയേശുവിനെ ഉപദ്രവിക്കാൻ ആഗ്രഹിച്ച രാജാവ് ആര്? (മത്തായി 2:3, 2:16)", ["ദാവീദ് രാജാവ്", "ഹേറോദേസ് രാജാവ്", "സോളമൻ രാജാവ്", "അഗസ്റ്റസ് സീസർ"], 1),
    ("മറിയത്തെയും യേശുവിനെയും സുരക്ഷിതരാക്കാൻ യൗസേപ്പ് ഏത് രാജ്യത്തേക്കാണ് കൊണ്ടുപോയത്? (മത്തായി 2:13-14)", ["ഈജിപ്ത്", "ഗ്രീസ്", "പേർഷ്യ", "റോം"], 0),
    ("യൗസേപ്പും മറിയവും ബേത്ലഹേമിലേക്ക് യാത്ര ചെയ്തത് എന്തിന്? (ലൂക്കാ 2:1-4)", ["ഒരു വിവാഹത്തിന്", "അഗസ്റ്റസ് സീസർ കല്പിച്ച ജനസംഖ്യാ കണക്കെടുപ്പിന്", "ദേവാലയം സന്ദർശിക്കാൻ", "സാധനങ്ങൾ വിൽക്കാൻ"], 1),
    ("യൗസേപ്പും മറിയവും ഏത് പട്ടണത്തിൽ നിന്നാണ് ബേത്ലഹേമിലേക്ക് പോയത്? (ലൂക്കാ 2:4)", ["നസറത്ത്", "കഫർണാം", "ബഥാനിയ", "ജറുസലേം"], 0),
    ("\"ഇമ്മാനുവേൽ\" എന്ന പേരിന്റെ അർത്ഥം എന്ത്? (മത്തായി 1:23)", ["സമാധാനത്തിന്റെ രാജകുമാരൻ", "ദൈവം നമ്മോടുകൂടെ", "ദാവീദിന്റെ പുത്രൻ", "ലോകത്തിന്റെ പ്രകാശം"], 1),
    ("മറിയത്തിന്റെ ബന്ധുവും സ്നാപക യോഹന്നാന്റെ അമ്മയും ആര്? (ലൂക്കാ 1:36, 1:57-60)", ["മാർത്ത", "അന്ന", "സാറാ", "എലിസബത്ത്"], 3),
    ("എലിസബത്തിന്റെ ഭർത്താവ് ആര്? (ലൂക്കാ 1:5)", ["യൗസേപ്പ്", "ഏലി", "ശിമയോൻ", "സഖറിയാ"], 3),
    ("മറിയത്തെ ഭാര്യയായി സ്വീകരിക്കാൻ ദൂതൻ യൗസേപ്പിനോട് പറഞ്ഞത് എങ്ങനെ? (മത്തായി 1:20)", ["ഒരു ഇടയനിലൂടെ", "ദേവാലയത്തിൽ വെച്ച്", "സ്വപ്നത്തിൽ", "ഒരു കത്തിലൂടെ"], 2),
    ("കുഞ്ഞിന് 'യേശു' എന്ന് പേരിടാൻ ദൂതൻ പറഞ്ഞ കാരണം? (മത്തായി 1:21)", ["അവൻ തന്റെ ജനത്തെ അവരുടെ പാപങ്ങളിൽ നിന്ന് രക്ഷിക്കും", "അത് മുത്തച്ഛന്റെ പേരായിരുന്നു", "അത് ഒരു നക്ഷത്രത്തിന്റെ പേരായിരുന്നു", "രാജാവ് കല്പിച്ചു"], 0),
    ("യൗസേപ്പ് ഏത് രാജാവിന്റെ വംശത്തിൽ പെട്ടവനായിരുന്നു? (ലൂക്കാ 2:4)", ["ഹേറോദേസ്", "ഫറവോ", "ദാവീദ്", "സാവൂൾ"], 2),
    ("ബേത്ലഹേമിനെ ബൈബിളിൽ എന്ത് വിളിക്കുന്നു? (ലൂക്കാ 2:4, 2:11)", ["സമാധാനത്തിന്റെ പട്ടണം", "ദാവീദിന്റെ പട്ടണം", "രാജാക്കന്മാരുടെ പട്ടണം", "വിശുദ്ധ നഗരം"], 1),
    ("ജനിച്ച ഉടനെ മറിയം ഉണ്ണിയേശുവിനെ എന്തിൽ പൊതിഞ്ഞു? (ലൂക്കാ 2:7)", ["ഇലകളിൽ", "തുണിയിൽ (പിള്ളക്കച്ചയിൽ)", "പട്ടുവസ്ത്രത്തിൽ", "ആട്ടിൻതോലിൽ"], 1),
    ("ഇടയന്മാർ കേട്ട ദൂതഗണത്തിന്റെ ഗീതം ഏത്? (ലൂക്കാ 2:14)", ["ഓശാന, ഓശാന", "ഹല്ലേലൂയ്യാ, ഉയിർത്തെഴുന്നേറ്റു", "അത്യുന്നതങ്ങളിൽ ദൈവത്തിന് മഹത്വം", "കർത്താവ് എന്റെ ഇടയൻ"], 2),
    ("ദൂതൻ ഇടയന്മാരോട് ആദ്യം പറഞ്ഞത് എന്ത്? (ലൂക്കാ 2:10)", ["ഉറങ്ങുക", "ആടുകളെ എണ്ണുക", "ഭയപ്പെടേണ്ട", "എഴുന്നേറ്റ് ഓടുക"], 2),
    ("ജ്ഞാനികൾ എവിടെ നിന്നാണ് ജറുസലേമിൽ എത്തിയത്? (മത്തായി 2:1)", ["വടക്കുനിന്ന്", "കിഴക്കുനിന്ന്", "പടിഞ്ഞാറുനിന്ന്", "കടലിൽ നിന്ന്"], 1),
    ("ജ്ഞാനികൾ ഹേറോദേസിന്റെ അടുത്തേക്ക് മടങ്ങാതിരുന്നത് എന്തുകൊണ്ട്? (മത്തായി 2:12)", ["മഴ പെയ്തതുകൊണ്ട്", "സ്വപ്നത്തിൽ മുന്നറിയിപ്പ് ലഭിച്ചതുകൊണ്ട്", "ഒട്ടകങ്ങൾ ക്ഷീണിച്ചതുകൊണ്ട്", "വഴി തെറ്റിയതുകൊണ്ട്"], 1),
    ("ദേവാലയത്തിൽ ഉണ്ണിയേശുവിനെ കൈകളിലെടുത്ത് ദൈവത്തെ സ്തുതിച്ച നീതിമാൻ ആര്? (ലൂക്കാ 2:25-28)", ["നിക്കോദേമോസ്", "ലാസർ", "സഖറിയാ", "ശിമയോൻ"], 3),
    ("ദേവാലയത്തിൽ വെച്ച് ഉണ്ണിയേശുവിനെക്കുറിച്ച് സംസാരിച്ച പ്രവാചകി ആര്? (ലൂക്കാ 2:36-38)", ["റൂത്ത്", "ദെബോറാ", "മിറിയാം", "അന്ന"], 3),
    ("എത്രാം ദിവസമാണ് ഉണ്ണിക്ക് 'യേശു' എന്ന് പേരിട്ടത്? (ലൂക്കാ 2:21)", ["മൂന്നാം ദിവസം", "ഒന്നാം ദിവസം", "നാല്പതാം ദിവസം", "എട്ടാം ദിവസം"], 3),
    ("ദേവാലയത്തിൽ സമർപ്പിച്ചപ്പോൾ അർപ്പിച്ച ബലി എന്ത്? (ലൂക്കാ 2:24)", ["ഒരു ജോടി ചെങ്ങാലിപ്രാവുകൾ അല്ലെങ്കിൽ രണ്ട് പ്രാവിൻകുഞ്ഞുങ്ങൾ", "ഒരു കാള", "സ്വർണ്ണനാണയങ്ങൾ", "ഏഴ് ആടുകൾ"], 0),
    ("മിശിഹാ ബേത്ലഹേമിൽ ജനിക്കുമെന്ന് പ്രവചിച്ച പ്രവാചകൻ ആര്? (മത്തായി 2:5-6, മീഖാ 5:2)", ["ഏലിയാ", "മീഖാ", "യോനാ", "മോശ"], 1),
    ("'കന്യക ഗർഭം ധരിച്ച് ഒരു പുത്രനെ പ്രസവിക്കും' എന്ന് പ്രവചിച്ചത് ആര്? (മത്തായി 1:22-23, ഏശയ്യാ 7:14)", ["ജെറമിയാ", "ഏശയ്യാ (യെശയ്യാവ്)", "ദാനിയേൽ", "ആമോസ്"], 1),
    ("Which reindeer has a red nose?", ["Dasher", "Comet", "Rudolph", "Blitzen"], 2),
    ("\"Stille Nacht\" (Silent Night) was first performed in which country?", ["Germany", "Switzerland", "Austria", "Poland"], 2),
    ("What does \"Frohe Weihnachten\" mean?", ["Happy New Year", "Merry Christmas", "Silent night", "Good luck"], 1),
    ("Which Christmas film stars Kevin McCallister?", ["Elf", "Home Alone", "The Polar Express", "Love Actually"], 1),
    ("What colour is the Grinch?", ["Red", "Blue", "Green", "Purple"], 2),
    ("Which country sends a Christmas tree to London's Trafalgar Square every year?", ["Finland", "Norway", "Canada", "Germany"], 1),
    ("How many reindeer pull Santa's sleigh, counting Rudolph?", ["9", "6", "8", "12"], 0),
    ("The poinsettia Christmas plant originally comes from...", ["China", "Mexico", "Egypt", "Sweden"], 1),
    ("St Nicholas lived in Myra. Which country is that in today?", ["Russia", "Greece", "Italy", "Turkey"], 3),
    ("\"Feliz Navidad\" means Merry Christmas in which language?", ["Italian", "Portuguese", "French", "Spanish"], 3),
]



def is_locked():
    return bool(OPEN_TS) and time.time() < OPEN_TS


def cards_locked():
    return bool(CARDS_TS) and time.time() < CARDS_TS


def quiz_locked():
    return not DATA.get("quizOpen")

def card_public(c):
    to = find(c["to"]) if c["to"] != "all" else None
    return {"id": c["id"], "to": c["to"], "toName": to["name"] if to else "Everyone", "from": c["from"],
            "scene": c["scene"], "greeting": c["greeting"], "note": c["note"], "at": c["at"],
            "photo": f"photos/{c['id']}.jpg" if c.get("hasPhoto") else None}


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
                                  "budget": BUDGET, "url": r.base_url(),
                                  "openAt": OPEN_TS * 1000 if OPEN_TS else None, "cardsAt": CARDS_TS * 1000 if CARDS_TS else None, "now": time.time() * 1000})
        if path == "/qr.svg":
            if not segno:
                return err("QR library missing: run  pip install segno", 500)
            buf = io.BytesIO()
            segno.make(r.base_url(), error="m").save(buf, kind="svg", scale=8, border=2, dark="#7a1020")
            return resp(200, buf.getvalue(), "image/svg+xml")
        if path == "/api/extras":
            with LOCK:
                board = []
                for pid, q in DATA.get("quiz", {}).items():
                    p = find(pid)
                    if p:
                        board.append({"name": p["name"], "photo": public(p)["photo"], "score": q["score"], "at": q["at"]})
                board.sort(key=lambda x: (-x["score"], x["at"]))
                return resp(200, {"party": DATA.get("party", {}), "bring": DATA.get("bring", []),
                                  "quizCount": QUIZ_PER_PLAYER, "quizOpen": bool(DATA.get("quizOpen")), "board": board,
                                  "played": list(DATA.get("quiz", {}).keys())})
        if path == "/api/cards":
            with LOCK:
                if cards_locked() and not r.is_host():
                    return resp(200, {"cards": [], "greetings": GREETINGS, "locked": True})
                return resp(200, {"cards": [card_public(c) for c in reversed(DATA.get("cards", [])) if c["to"] == "all"],
                                  "greetings": GREETINGS})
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
            if OPEN_TS and time.time() < OPEN_TS:
                return err(f"Patience! Your Christmas friend is revealed on {OPEN_LABEL}. 🎄")
            p = find(str(b.get("id")))
            if not p:
                return err("Unknown person.")
            problem = verify_pin(p, b.get("pin"))
            if problem:
                return err(problem)
            p["drawn"] = True
            save(DATA)
            target = find(DATA["assign"][p["id"]])
            return resp(200, {"you": p["name"], "friend": public(target)})

        if path == "/api/cards":
            if cards_locked() and not r.is_host():
                return err(f"Patience! Wish cards open on {CARDS_LABEL}. 🎄")
            cards = DATA.setdefault("cards", [])
            if len(cards) >= 500:
                return err("The card box is full. Ask the host to delete some cards.")
            to = str(b.get("to", "all"))
            if to != "all" and not find(to):
                return err("Choose who the card is for.")
            sender = str(b.get("from", "")).strip()[:40] or "Your Secret Santa"
            scene = str(b.get("scene", ""))
            if scene not in SCENES:
                return err("Choose a scene for your card.")
            greeting = str(b.get("greeting", ""))
            if greeting not in GREETINGS:
                return err("Choose a greeting.")
            note = str(b.get("note", "")).strip()
            if len(note.split()) > MAX_WORDS or len(note) > 2000:
                return err(f"Your note can have up to {MAX_WORDS} words.")
            c = {"id": uuid.uuid4().hex[:12], "to": to, "from": sender, "scene": scene,
                 "greeting": greeting, "note": note, "at": int(time.time() * 1000), "hasPhoto": False}
            if b.get("photo"):  # optional picture, e.g. you with your Christmas friend
                if not save_photo(c, b.get("photo")):
                    return err("That photo could not be read. Try another one.")
                c.pop("v", None)
            cards.append(c)
            save(DATA)
            return resp(200, card_public(c))

        if path == "/api/cards/inbox":
            if cards_locked() and not r.is_host():
                return err(f"Patience! Wish cards open on {CARDS_LABEL}. 🎄")
            p = find(str(b.get("id")))
            if not p:
                return err("Choose your name.")
            problem = verify_pin(p, b.get("pin"))
            if problem:
                return err(problem)
            save(DATA)
            mine = [card_public(c) for c in reversed(DATA.get("cards", [])) if c["to"] == p["id"]]
            return resp(200, {"name": p["name"], "cards": mine})

        if path == "/api/bring":
            items = DATA.setdefault("bring", [])
            who = str(b.get("who", "")).strip()[:40]
            what = str(b.get("what", "")).strip()[:80]
            if not who or not what:
                return err("Write your name and what you bring.")
            if len(items) >= 150:
                return err("The list is full.")
            items.append({"id": uuid.uuid4().hex[:12], "who": who, "what": what})
            save(DATA)
            return resp(200, {"ok": True})

        if path == "/api/quiz/questions":
            if quiz_locked() and not r.is_host():
                return err("The quiz isn't open yet. The host will open it at the party. 🎤")
            p = find(str(b.get("id")))
            if not p:
                return err("Choose your name.")
            sets = DATA.setdefault("quizQs", {})
            idx = sets.get(p["id"])
            if not idx or any(not isinstance(i, int) or i >= len(QUIZ) for i in idx):
                idx = random.SystemRandom().sample(range(len(QUIZ)), min(QUIZ_PER_PLAYER, len(QUIZ)))
                sets[p["id"]] = idx
                save(DATA)
            return resp(200, {"quiz": [{"q": QUIZ[i][0], "options": QUIZ[i][1]} for i in idx]})

        if path == "/api/quiz":
            if quiz_locked() and not r.is_host():
                return err("The quiz isn't open yet. The host will open it at the party. 🎤")
            p = find(str(b.get("id")))
            if not p:
                return err("Choose your name.")
            played = DATA.setdefault("quiz", {})
            if p["id"] in played:
                return err(f"{p['name']} has already played. Score: {played[p['id']]['score']} / {QUIZ_PER_PLAYER}.")
            problem = verify_pin(p, b.get("pin"))
            if problem:
                return err(problem)
            idx = DATA.get("quizQs", {}).get(p["id"])
            if not idx:
                return err("Start the quiz first.")
            answers = b.get("answers")
            if not isinstance(answers, list) or len(answers) != len(idx):
                return err("Answer every question first.")
            correct = [QUIZ[i][2] for i in idx]
            score = sum(1 for given, right in zip(answers, correct) if given == right)
            played[p["id"]] = {"score": score, "at": int(time.time() * 1000)}
            save(DATA)
            return resp(200, {"score": score, "total": len(idx), "correct": correct})

        if path == "/api/hostcheck":
            return resp(200, {"ok": r.is_host()})

        # ---- host-only actions ----
        if not r.is_host():
            return err("Only the host can do that." + (" Tap the Host tile and enter the host PIN." if HOST_PIN else ""), 403)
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
        if path == "/api/party":
            DATA["party"] = {k: str(b.get(k, "")).strip()[:lim] for k, lim in
                             (("title", 80), ("date", 10), ("time", 5), ("place", 120), ("notes", 600))}
            save(DATA)
            return resp(200, {"ok": True})
        m = re.fullmatch(r"/api/bring/([0-9a-f]{12})/delete", path)
        if m:
            DATA["bring"] = [i for i in DATA.get("bring", []) if i["id"] != m.group(1)]
            save(DATA)
            return resp(200, {"ok": True})
        if path == "/api/quiz/open":
            DATA["quizOpen"] = bool(b.get("open"))
            save(DATA)
            return resp(200, {"ok": True, "quizOpen": DATA["quizOpen"]})
        if path == "/api/quiz/reset":
            DATA["quiz"] = {}
            DATA["quizQs"] = {}
            save(DATA)
            return resp(200, {"ok": True})
        m = re.fullmatch(r"/api/cards/([0-9a-f]{12})/delete", path)
        if m:
            cards = DATA.get("cards", [])
            c = next((c for c in cards if c["id"] == m.group(1)), None)
            if c:
                cards.remove(c)
                try:
                    os.remove(os.path.join(PHOTO_DIR, c["id"] + ".jpg"))
                except OSError:
                    pass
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
    print("\n  🎄  Christmas 2026 @Dortmund is running!\n")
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
