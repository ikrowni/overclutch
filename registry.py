"""Macro packs and game policies: Ed25519 (minisign) signature check, pack validation, risk levels.
Packs are plain data. Anything not on the lists below is refused."""
import base64, hashlib, hmac, json, os

# The maintainer's minisign public key (base64). While it is empty, packs are checked by SHA-256 only and shown as
# "not signed".
PUBLIC_KEY = ""

# ---------------------------------------------------------------- Ed25519 (RFC 8032), plain Python
P = 2 ** 255 - 19
L = 2 ** 252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, P - 2, P) % P
I = pow(2, (P - 1) // 4, P)


def _add(a, b):
    A, B = (a[1] - a[0]) * (b[1] - b[0]) % P, (a[1] + a[0]) * (b[1] + b[0]) % P
    C, E = 2 * a[3] * b[3] * D % P, 2 * a[2] * b[2] % P
    e, f, g, h = B - A, E - C, E + C, B + A
    return e * f % P, g * h % P, f * g % P, e * h % P


def _mul(s, p):
    q = (0, 1, 1, 0)
    while s:
        if s & 1:
            q = _add(q, p)
        p = _add(p, p)
        s >>= 1
    return q


def _x(y, sign):
    if y >= P:
        return None
    x2 = (y * y - 1) * pow(D * y * y + 1, P - 2, P) % P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (P + 3) // 8, P)
    if (x * x - x2) % P:
        x = x * I % P
    if (x * x - x2) % P:
        return None
    return P - x if (x & 1) != sign else x


_gy = 4 * pow(5, P - 2, P) % P
_gx = _x(_gy, 0)
G = (_gx, _gy, 1, _gx * _gy % P)


def _pack(p):
    z = pow(p[2], P - 2, P)
    return (p[1] * z % P | ((p[0] * z % P & 1) << 255)).to_bytes(32, "little")


def _unpack(b):
    y = int.from_bytes(b, "little")
    sign, y = y >> 255, y & ((1 << 255) - 1)
    x = _x(y, sign)
    return None if x is None else (x, y, 1, x * y % P)


def _h(b):
    return int.from_bytes(hashlib.sha512(b).digest(), "little")


def ed25519_public(seed):
    h = hashlib.sha512(seed).digest()
    a = (int.from_bytes(h[:32], "little") & ((1 << 254) - 8)) | (1 << 254)
    return _pack(_mul(a, G)), a, h[32:]


def ed25519_sign(seed, msg):
    pub, a, prefix = ed25519_public(seed)
    r = _h(prefix + msg) % L
    R = _pack(_mul(r, G))
    s = (r + _h(R + pub + msg) % L * a) % L
    return R + s.to_bytes(32, "little")


def ed25519_verify(pub, msg, sig):
    if len(pub) != 32 or len(sig) != 64:
        return False
    A, R, s = _unpack(pub), _unpack(sig[:32]), int.from_bytes(sig[32:], "little")
    if A is None or R is None or s >= L:
        return False
    a, b = _mul(s, G), _add(R, _mul(_h(sig[:32] + pub + msg) % L, A))
    return (a[0] * b[2] - b[0] * a[2]) % P == 0 and (a[1] * b[2] - b[1] * a[2]) % P == 0


# ---------------------------------------------------------------- minisign files
def minisign_sign(seed, key_id, data, comment):
    sig = ed25519_sign(seed, hashlib.blake2b(data).digest())
    glob = ed25519_sign(seed, sig + comment.encode())
    return ("untrusted comment: signature from Overclutch packs\n" +
            base64.b64encode(b"ED" + key_id + sig).decode() + "\ntrusted comment: " + comment + "\n" +
            base64.b64encode(glob).decode() + "\n")


def minisign_verify(public_key, data, sig_text):
    """The trusted comment if `data` carries a valid signature, else None."""
    try:
        pk = base64.b64decode(public_key, validate=True)
        lines = sig_text.replace("\r", "").split("\n")
        raw = base64.b64decode(lines[1], validate=True)
        if len(pk) != 42 or pk[:2] != b"Ed" or len(raw) != 74 or raw[:2] != b"ED" or raw[2:10] != pk[2:10]:
            return None
        if not lines[2].startswith("trusted comment: "):
            return None
        comment, sig = lines[2][len("trusted comment: "):], raw[10:]
        if not ed25519_verify(pk[10:], hashlib.blake2b(data).digest(), sig):
            return None
        return comment if ed25519_verify(pk[10:], sig + comment.encode(), base64.b64decode(lines[3])) else None
    except Exception:
        return None


def verify_file(data, sig_text):
    """True when no key is set up yet, or when the file carries our signature."""
    return not PUBLIC_KEY or minisign_verify(PUBLIC_KEY, data, sig_text or "") is not None


def canon(data):
    """Bytes with LF line ends: Git may change them, the signature must not care."""
    return data.replace(b"\r\n", b"\n")


def sha256(data):
    return hashlib.sha256(canon(data)).hexdigest()


# ---------------------------------------------------------------- pack rules
MAX_PACK = 512 * 1024
TIERS = ("low", "medium", "high", "banned")
TIER_TEXT = {"low": "No known limits", "medium": "Check the rules", "high": "Online rules", "banned": "Not allowed online"}
STEP_KEYS = {"press": {"key"}, "release": {"key"}, "tap": {"key", "hold_ms"}, "delay": {"ms"},
             "delay_var": {"var", "default_ms"}, "text": {"text"}, "mouse_move": {"x", "y"}, "scroll": {"clicks"},
             "window": {"do"}}
MACRO_KEYS = {"id", "name", "type", "enabled", "hotkey", "layer", "trigger", "profile", "humanize", "playback",
              "stage1", "stage2", "hold_steps", "release_steps", "stage1_repeat_while_held",
              "stage2_repeat_while_held", "left", "right", "flow", "category", "description", "group", "gif"}
DOC_KEYS = {"format", "version", "macros", "delay_vars", "mappings", "profile", "layers", "pack", "media"}
UNSAFE_STEPS = ("launch", "open_url", "layout", "clip")     # these reach outside the game, so they never come from a file
MACRO_TYPES = ("simple", "staged", "conditional", "sequence", "flow")


def _num(v, lo=-1e7, hi=1e7):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi


def check_steps(steps, where):
    if not isinstance(steps, list) or len(steps) > 2000:
        return f"{where}: bad step list"
    for s in steps:
        if not isinstance(s, dict) or not isinstance(s.get("type"), str) or s["type"] not in STEP_KEYS:
            return f"{where}: step type {s.get('type') if isinstance(s, dict) else s!r} is not allowed"
        if set(s) - STEP_KEYS[s["type"]] - {"type"}:
            return f"{where}: unknown fields in {s['type']}"
        for k, v in s.items():
            if k in ("ms", "hold_ms", "default_ms"):
                if not _num(v, 0, 600000):
                    return f"{where}: bad {k}"
            elif k in ("x", "y", "clicks"):
                if not _num(v, -100000, 100000):
                    return f"{where}: bad {k}"
            elif not isinstance(v, str) or len(v) > 2000:
                return f"{where}: bad {k}"
    return None


def check_flow(blocks, where, depth=0):
    import logic
    if not isinstance(blocks, list) or len(blocks) > 300 or depth > 8:
        return f"{where}: bad flow"
    for b in blocks:
        if not isinstance(b, dict) or b.get("b") not in logic.BLOCKS or set(b) - logic.BLOCK_KEYS:
            return f"{where}: flow block not allowed"
        for k, v in b.items():
            if k in ("body", "other"):
                err = check_flow(v, where, depth + 1)
                if err:
                    return err
            elif k == "cond":
                if not isinstance(v, dict) or any(not isinstance(x, (str, int, float)) or len(str(x)) > 200
                                                  for x in v.values()):
                    return f"{where}: bad condition"
            elif not (_num(v) or (isinstance(v, str) and len(v) <= 200)):
                return f"{where}: bad {k}"
    return None


def check_doc(doc):
    """None when a macro file is well-formed and only holds allowed data, else why not."""
    if not isinstance(doc, dict) or doc.get("format") not in ("overclutch-macro", "gma-rebuild-macro"):
        return "not an Overclutch macro file"
    if set(doc) - DOC_KEYS:
        return "unknown fields: " + ", ".join(sorted(map(str, set(doc) - DOC_KEYS)))
    ms = doc.get("macros")
    if not isinstance(ms, list) or not 1 <= len(ms) <= 200:
        return "bad macro list"
    for m in ms:
        if not isinstance(m, dict) or not all(isinstance(m.get(k), str) and 0 < len(m[k]) <= 120
                                              for k in ("id", "name", "type")):
            return "a macro has no id, name or type"
        n = m["name"]
        if m["type"] not in MACRO_TYPES:
            return f"{n}: unknown type"
        if set(m) - MACRO_KEYS:
            return f"{n}: unknown fields {', '.join(sorted(map(str, set(m) - MACRO_KEYS)))}"
        if not all(isinstance(m.get(k), (str, type(None))) for k in ("layer", "trigger", "playback", "left", "right", "profile",
                                                                     "group", "gif")):
            return f"{n}: bad settings"
        hk = m.get("hotkey") or []
        if not isinstance(hk, list) or len(hk) > 3 or not all(isinstance(k, str) and len(k) < 40 for k in hk):
            return f"{n}: bad hotkey"
        for sk in ("stage1", "stage2", "hold_steps", "release_steps"):
            err = check_steps(m.get(sk) or [], n)
            if err:
                return err
        err = check_flow(m.get("flow") or [], n)
        if err:
            return err
    for k, ok in (("delay_vars", _num), ("mappings", lambda v: isinstance(v, str) and len(v) < 40)):
        d = doc.get(k) or {}
        if not isinstance(d, dict) or len(d) > 300 or not all(isinstance(a, str) and ok(v) for a, v in d.items()):
            return f"bad {k}"
    p = doc.get("profile") or {}
    if not isinstance(p, dict) or not isinstance(p.get("name", ""), str) or not all(
            isinstance(e, str) and "\\" not in e and "/" not in e for e in p.get("exes") or []):
        return "bad profile"
    for k in ("exes", "titles", "classes", "exclude"):
        if not isinstance(p.get(k) or [], list) or not all(isinstance(e, str) and len(e) <= 300 for e in p.get(k) or []):
            return "bad profile"
    md = doc.get("media") or {}
    if not isinstance(md, dict) or len(md) > 50 or not all(isinstance(v, str) and len(v) < 6_000_000 for v in md.values()):
        return "bad pictures"
    if not isinstance(doc.get("layers") or [], list) or not all(isinstance(l, dict) for l in doc.get("layers") or []):
        return "bad layers"
    return None


def drop_unsafe(doc):
    """Remove steps that start programs or open links from an imported file. Returns how many."""
    n = 0
    for m in doc.get("macros", []):
        if m.get("type") == "script" or m.get("script"):
            n += 1
            m.pop("script", None)
            if m.get("type") == "script":
                m["type"] = "simple"
        for sk in ("stage1", "stage2", "hold_steps", "release_steps"):
            if m.get(sk):
                keep = [s for s in m[sk] if s.get("type") not in UNSAFE_STEPS]
                n += len(m[sk]) - len(keep)
                m[sk] = keep
    return n


def clean_file(doc):
    """A checked copy of a macro file picked by the user. Raises ValueError when it is damaged. Fields this version
    doesn't know are left out, so a file from a newer version still comes in."""
    try:
        doc = {k: v for k, v in json.loads(json.dumps(doc)).items() if k in DOC_KEYS}
        ms = doc["macros"]
        drop_unsafe(doc)
        for n, m in enumerate(ms):
            m = ms[n] = {k: v for k, v in m.items() if k in MACRO_KEYS}
            for sk in ("stage1", "stage2", "hold_steps", "release_steps"):
                m[sk] = [{k: v for k, v in s.items() if k == "type" or k in STEP_KEYS.get(s["type"], ())}
                         for s in m.get(sk) or []]
                if not m[sk]:
                    m.pop(sk)
            m.setdefault("stage1", [])
        err = check_doc(doc)
    except (TypeError, AttributeError, KeyError, RecursionError):
        err = "the file is damaged"
    if err:
        raise ValueError(err)
    return doc


def check_pack(entry, data, app_version, policy):
    """None when downloaded bytes match their index entry and follow the rules, else why not."""
    from updater import parse_version
    if len(data) > 16 * MAX_PACK:           # a pack may carry preview GIFs
        return "the pack is too big"
    if entry.get("sha256") and not hmac.compare_digest(str(entry["sha256"]).lower(), sha256(data)):
        return "the download doesn't match its checksum"
    if entry.get("min_app") and parse_version(entry["min_app"]) > parse_version(app_version):
        return f"it needs Overclutch {entry['min_app']} or newer"
    try:
        doc = json.loads(data)
    except ValueError:
        return "the file is damaged"
    try:
        err = check_doc(doc)
    except (TypeError, AttributeError, KeyError, RecursionError):
        err = "the file is damaged"
    if err:
        return err
    if entry.get("risk", "low") not in TIERS or entry.get("risk") == "banned":
        return "this kind of pack isn't allowed"
    if game_policy(policy, (doc.get("profile") or {}).get("exes"))["tier"] == "banned":
        return "this game doesn't allow tools like this at all"
    return None


def load_index(data, sig_text, public_key=None):
    """(index, signed?) from index.json bytes. Raises ValueError when a required signature is missing or wrong."""
    public_key = PUBLIC_KEY if public_key is None else public_key
    if len(data) > MAX_PACK:
        raise ValueError("the pack list is too big")
    signed = False
    if public_key:
        if minisign_verify(public_key, canon(data), sig_text or "") is None:
            raise ValueError("the pack list's signature is not valid")
        signed = True
    index = json.loads(data)
    if not isinstance(index, dict) or not isinstance(index.get("packs"), list):
        raise ValueError("the pack list is damaged")
    return index, signed


# ---------------------------------------------------------------- game policies
def load_policy(here):
    try:
        path = os.path.join(here, "policy.json")
        with open(path if os.path.exists(path) else os.path.join(here, "packs", "policy.json"), encoding="utf-8") as f:
            return clean_policy(json.load(f))
    except (OSError, ValueError):
        return {"version": 0, "games": []}


def clean_policy(d):
    games = [g for g in d.get("games", []) if isinstance(g, dict) and g.get("tier") in TIERS and
             isinstance(g.get("exes"), list) and isinstance(g.get("name"), str)]
    return {"version": int(d.get("version", 0)), "games": games}


def game_policy(policy, exes):
    """The policy for a program list: the strictest match, or a low-risk default."""
    want = {str(e).lower() for e in exes or []}
    hits = [g for g in policy["games"] if want & {e.lower() for e in g["exes"]}]
    if not hits:
        return {"tier": "low", "name": "", "summary": "", "source": ""}
    return max(hits, key=lambda g: TIERS.index(g["tier"]))


def macro_actions(m):
    """How many separate things one press of this macro does."""
    import logic
    if m.get("type") in ("flow", "conditional", "script"):
        return 2
    n = sum(s["type"] in ("press", "tap", "scroll", "mouse_move") or (s["type"] == "text" and len(s.get("text", "")) > 1)
            for s in logic.all_steps(m))
    return 2 if n and logic.mode_of(m) in ("hold", "toggle") else n


def risk_of(policy, profile, macros=()):
    """(tier, why) for a context. A game with strict rules is high risk once a macro does more than one thing per
    press; plain one-to-one buttons there are medium."""
    g = game_policy(policy, (profile or {}).get("exes"))
    if g["tier"] == "banned":
        return "banned", g
    if g["tier"] == "high":
        multi = any(m.get("enabled") and macro_actions(m) > 1 for m in macros)
        return ("high" if multi and not profile.get("one_action") else "medium"), g
    return g["tier"], g
