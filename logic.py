"""Pure rules with no Windows calls: what a macro's mode is, which contexts and layers apply, bulk timing edits,
stick-to-key shaping and the plain-text explanation of a macro."""
import functools, math, re

STAGES = ("stage1", "stage2", "hold_steps", "release_steps")
TRIGGERS = (("On press", "press"), ("On tap", "tap"), ("On hold", "hold"), ("On double tap", "double"),
            ("On release", "release"), ("Press + release", "both"))
MODES = (("Once", "once"), ("Repeat while held", "hold"), ("Repeat on / off", "toggle"),
         ("Hold until pressed again", "latch"), ("Press, hold, release", "sequence"), ("2-Stage", "staged"),
         ("Flow (blocks)", "flow"), ("Script (Lua)", "script"))
SHORT_MODES = {"once": "Once", "hold": "Repeat", "toggle": "On / off", "latch": "Hold lock", "sequence": "Sequence",
               "staged": "2-Stage", "flow": "Flow", "script": "Script"}
LAYER_MODES = (("While held", "hold"), ("On / off", "toggle"), ("Next macro only", "sticky"))


def all_steps(m):
    out = [s for sk in STAGES for s in m.get(sk) or []]
    return out + [{"type": "tap", "key": b["key"], "hold_ms": b.get("hold_ms", 10)}
                  for b in walk(m.get("flow")) if b.get("b") == "tap" and m.get("type") == "flow"]


SCRIPT_START = 'tap("a", 20)   -- press A for 20 ms\nwait(100)\n'


# ---------------------------------------------------------------- flow blocks
BLOCKS = {"clip": "Play macro", "tap": "Tap", "wait": "Wait", "until": "Wait until", "if": "If", "repeat": "Repeat",
          "set": "Set number", "stop": "Stop here"}
BLOCK_KEYS = {"b", "macro", "key", "hold_ms", "ms", "cond", "body", "other", "how", "n", "var", "op", "value"}
CONDS = (("button is held", "held"), ("button is not held", "not_held"), ("number", "var"), ("app in front is", "app"),
         ("screen color at", "pixel"))
COMPARE = (("=", "eq"), ("is not", "ne"), ("<", "lt"), (">", "gt"))
MAX_DEPTH = 8


def new_block(kind):
    out = {"b": kind}
    out.update({"clip": {"macro": ""}, "tap": {"key": "space", "hold_ms": 10}, "wait": {"ms": 100},
                "until": {"cond": new_cond(), "ms": 1000}, "if": {"cond": new_cond(), "body": [], "other": []},
                "repeat": {"how": "times", "n": 3, "cond": new_cond(), "body": []},
                "set": {"var": "count", "op": "add", "value": 1}}.get(kind, {}))
    return out


def new_cond(kind="held"):
    return {"held": {"k": "held", "key": "gamepad_a"}, "not_held": {"k": "not_held", "key": "gamepad_a"},
            "var": {"k": "var", "var": "count", "op": "lt", "value": 3}, "app": {"k": "app", "exe": ""},
            "pixel": {"k": "pixel", "x": 0, "y": 0, "color": "#ffffff", "tol": 20}}[kind]


def walk(blocks):
    """Every block, outer ones first."""
    for b in blocks or []:
        yield b
        for k in ("body", "other"):
            yield from walk(b.get(k))


def clips_of(m, get, seen=None):
    """Every macro a flow or a stick picker plays, directly or through another one."""
    seen = {m["id"]} if seen is None else seen
    out = []
    for i in [b.get("macro") for b in walk(m.get("flow"))] + [m.get("left"), m.get("right")]:
        x = get(i) if i else None
        if x and i not in seen:
            seen.add(i)
            out += [x] + clips_of(x, get, seen)
    return out


def test_cond(c, nums, held, exe):
    k = (c or {}).get("k")
    if k in ("held", "not_held"):
        return bool(held(c.get("key", ""))) == (k == "held")
    if k == "app":
        want = str(c.get("exe", "")).lower()
        return bool(want) and want == (exe or "").lower()
    if k == "var":
        a, b = nums.get(c.get("var"), 0), c.get("value", 0)
        return {"eq": a == b, "ne": a != b, "lt": a < b, "gt": a > b}.get(c.get("op"), False)
    return False


def color_near(rgb, want, tol):
    try:
        w = tuple(int(str(want).lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return False
    return rgb is not None and all(abs(a - b) <= tol for a, b in zip(rgb, w))


def cond_text(c, hot=lambda k: k):
    c = c or {}
    k = c.get("k")
    if k in ("held", "not_held"):
        return f"{hot(c.get('key', ''))} is {'' if k == 'held' else 'not '}held"
    if k == "pixel":
        return f"the screen at {c.get('x', 0)}, {c.get('y', 0)} is {c.get('color')}"
    if k == "app":
        return f"{c.get('exe') or 'no app'} is in front"
    op = {v: t for t, v in COMPARE}.get(c.get("op"), "=")
    return f"{c.get('var')} {op} {c.get('value', 0):g}"


def flow_text(blocks, get, hot=lambda k: k, indent=0):
    out, pad = [], "  " * indent
    for b in blocks or []:
        k = b.get("b")
        if k == "clip":
            x = get(b.get("macro"))
            out.append(pad + f"play {x['name'] if x else 'nothing'}")
        elif k == "tap":
            out.append(pad + f"tap {hot(b['key'])} for {b.get('hold_ms', 10):g} ms")
        elif k == "wait":
            out.append(pad + f"wait {b.get('ms', 0):g} ms")
        elif k == "until":
            out.append(pad + f"wait until {cond_text(b.get('cond'), hot)}, at most {b.get('ms', 0):g} ms")
        elif k == "set":
            out.append(pad + (f"add {b.get('value', 0):g} to {b.get('var')}" if b.get("op") == "add" else
                              f"set {b.get('var')} to {b.get('value', 0):g}"))
        elif k == "stop":
            out.append(pad + "stop here")
        elif k == "if":
            out.append(pad + f"if {cond_text(b.get('cond'), hot)}:")
            out += flow_text(b.get("body"), get, hot, indent + 1)
            if b.get("other"):
                out += [pad + "otherwise:"] + flow_text(b["other"], get, hot, indent + 1)
        elif k == "repeat":
            out.append(pad + {"times": f"repeat {b.get('n', 1)} times:", "held": "repeat while the hotkey is held:",
                              "cond": f"repeat while {cond_text(b.get('cond'), hot)}:"}[b.get("how", "times")])
            out += flow_text(b.get("body"), get, hot, indent + 1)
    return out


def actions_of(m):
    """The macro as single actions for "one action per press": [(kind, value)]."""
    out = []
    for sk, _ in lanes_of(m):
        for s in m.get(sk) or []:
            if s["type"] in ("press", "tap"):
                out.append(("key", s["key"]))
            elif s["type"] == "text":
                out += [("char", c) for c in s.get("text", "")]
            elif s["type"] in ("mouse_move", "scroll", "launch", "open_url", "window", "layout", "clip"):
                out.append(("step", s))
    return out


def mode_of(m):
    if m.get("type") in ("staged", "sequence", "conditional", "flow", "script"):
        return m["type"]
    if m.get("playback") in ("toggle", "latch"):
        return m["playback"]
    return "hold" if m.get("stage1_repeat_while_held") else "once"


def set_mode(m, mode):
    m["type"] = mode if mode in ("staged", "sequence", "flow", "script") else "simple"
    m["playback"] = mode if mode in ("toggle", "latch") else None
    m["stage1_repeat_while_held"] = mode == "hold"
    if mode == "staged":
        m.setdefault("stage2", [])
        m.setdefault("stage2_repeat_while_held", False)
    if mode == "sequence":
        m.setdefault("hold_steps", [])
        m.setdefault("release_steps", [])
    if mode == "flow":
        m.setdefault("flow", [])
    if mode == "script":
        m.setdefault("script", SCRIPT_START)


def lanes_of(m):
    """[(steps key, title)] the macro's mode really plays."""
    return {"sequence": (("stage1", "On press"), ("hold_steps", "While held"), ("release_steps", "On release")),
            "staged": (("stage1", "Stage 1"), ("stage2", "Stage 2")),
            "conditional": (), "flow": (), "script": ()}.get(mode_of(m), (("stage1", "Steps"),))


def trigger_of(m):
    t = m.get("trigger")
    return t if t in ("tap", "hold", "double", "release", "both") else "press"


def triggers_clash(a, b):
    """Would two macros on one button both fire from the same press?"""
    if a == b or "both" in (a, b):
        return True
    return "press" in (a, b) and "release" not in (a, b)


# ---------------------------------------------------------------- contexts
def is_regex(pattern):
    return len(pattern) > 2 and pattern[0] == pattern[-1] == "/"


@functools.lru_cache(maxsize=2000)
def text_match(pattern, text):
    """`/regex/` is a regular expression; anything else means "contains". Case never matters."""
    if is_regex(pattern):
        try:
            return re.search(pattern[1:-1], text, re.I) is not None
        except re.error:
            return False
    return pattern.lower() in text.lower()


def pattern_error(pattern):
    if is_regex(pattern):
        try:
            re.compile(pattern[1:-1])
        except re.error as ex:
            return str(ex)
    return None


def scope_rank(p):
    """How specific a context is: 0 = everywhere, then one point per kind of rule."""
    return sum(bool(p.get(k)) for k in ("exes", "titles", "classes"))


def context_matches(p, exe, title="", cls=""):
    exe, title, cls = (exe or "").lower(), (title or "")[:256], cls or ""
    for x in p.get("exclude") or []:
        if x.lower() == exe or (not x.lower().endswith(".exe") and text_match(x, title)):
            return False
    if p.get("exes") and exe not in [e.lower() for e in p["exes"]]:
        return False
    if p.get("titles") and not any(text_match(t, title) for t in p["titles"]):
        return False
    if p.get("classes") and not any(c.lower() == cls.lower() for c in p["classes"]):
        return False
    return True


# ---------------------------------------------------------------- layers
def layers_of(settings):
    """All layers: {id, name, keys, mode, pass}. A modifier button from older versions counts as layer "mod"."""
    out = [l for l in settings.get("layers") or [] if l.get("keys")]
    mod = settings.get("modifier_key")
    if mod and not any(l["id"] == "mod" for l in out):
        out.append({"id": "mod", "name": "Alternate", "keys": [mod], "mode": "hold"})
    return out


def layer_by_id(settings, lid):
    return next((l for l in layers_of(settings) if l["id"] == lid), None)


def layer_of(m, settings):
    """The macro's layer id, 'base', or 'off' when its layer doesn't exist (yet)."""
    lid = m.get("layer") or "base"
    if lid == "base":
        return "base"
    return lid if layer_by_id(settings, lid) else "off"


def full_hotkey(m, settings):
    """The buttons that must be held, including the keys of a hold layer."""
    hk = list(m.get("hotkey") or [])
    l = layer_by_id(settings, m.get("layer")) if hk else None
    if l and l.get("mode", "hold") == "hold":
        return [k for k in l["keys"] if k not in hk] + hk
    return hk


# ---------------------------------------------------------------- bulk timing edits
def _ms(v):
    v = round(v, 2)
    return int(v) if v == int(v) else v


def wait_ms(s, dv):
    return s.get("ms", 0) if s["type"] == "delay" else dv.get(s.get("var"), s.get("default_ms", 0))


def to_events(steps, dv):
    """[(time, step)] without waits, plus the total length. Taps become a press and a release."""
    t, out = 0.0, []
    for s in steps:
        if s["type"] in ("delay", "delay_var"):
            t += wait_ms(s, dv)
        elif s["type"] == "tap":
            out.append((t, {"type": "press", "key": s["key"]}))
            t += s.get("hold_ms", 10)
            out.append((t, {"type": "release", "key": s["key"]}))
        else:
            out.append((t, dict(s)))
    return out, t


def from_events(events, total):
    events = sorted(events, key=lambda e: e[0])         # stable: equal times keep their order
    out, at = [], 0
    for t, s in events:
        gap = _ms(round(t, 2) - at)
        if gap > 0:
            out.append({"type": "delay", "ms": gap})
            at = round(at + gap, 2)
        out.append(s)
    if round(total, 2) > at:
        out.append({"type": "delay", "ms": _ms(round(total, 2) - at)})
    return out


def quantize(steps, dv, grid, strength=1.0):
    """Move every input toward the nearest grid line. A hold never shrinks away: it keeps at least one tick (or its
    own length, if that was shorter and the snap is partial)."""
    ev, total = to_events(steps, dv)

    def snap(t):
        return t + (round(t / grid) * grid - t) * strength
    out, down, last = [], {}, {}
    for t, s in ev:
        k, n = s.get("key"), snap(t)
        if s["type"] == "press":
            n = max(n, last.get(k, n))          # never before the same key's previous release
            down[k] = (t, n)
        elif s["type"] == "release" and k in down:
            t0, n0 = down.pop(k)
            n = max(n, n0 + (grid if strength >= 1 else min(grid, t - t0)))
        if k is not None:
            last[k] = n
        out.append((n, s))
    return from_events(out, max([snap(total)] + [t for t, _ in out]))


def scale(steps, dv, factor, first=0, last=None):
    """Stretch or squeeze the waits and tap holds of steps first..last (inclusive)."""
    out = [dict(s) for s in steps]
    for s in out[first:(len(out) if last is None else last + 1)]:
        if s["type"] in ("delay", "delay_var"):
            ms = _ms(wait_ms(s, dv) * factor)
            s.clear()
            s.update(type="delay", ms=ms)
        elif s["type"] == "tap":
            s["hold_ms"] = _ms(s.get("hold_ms", 10) * factor)
    return out


def shift_lane(steps, dv, key, ms):
    """Move every press and release of one key earlier or later (never before the start)."""
    ev, total = to_events(steps, dv)
    mine = [t for t, s in ev if s.get("key") == key]
    if not mine:
        return [dict(s) for s in steps]
    ms = max(ms, -min(mine))
    ev = [(t + ms, s) if s.get("key") == key else (t, s) for t, s in ev]
    return from_events(ev, max([total] + [t for t, _ in ev]))


def remove_chatter(steps, dv, gap_ms):
    """Join presses of the same key that are closer together than gap_ms (a bouncing switch)."""
    ev, total = to_events(steps, dv)
    drop, up = set(), {}
    for i, (t, s) in enumerate(ev):
        k = s.get("key")
        if s["type"] == "release":
            up[k] = (i, t)
        elif s["type"] == "press" and k in up:
            j, t0 = up.pop(k)
            if t - t0 < gap_ms:
                drop |= {i, j}
    return from_events([e for i, e in enumerate(ev) if i not in drop], total)


def merge_overlaps(steps, dv):
    """A key pressed again while already down becomes one long press; releases of keys that aren't down go."""
    ev, total = to_events(steps, dv)
    depth, out = {}, []
    for t, s in ev:
        k = s.get("key")
        if s["type"] == "press":
            depth[k] = depth.get(k, 0) + 1
            if depth[k] > 1:
                continue
        elif s["type"] == "release":
            if not depth.get(k):
                continue
            depth[k] -= 1
            if depth[k]:
                continue
        out.append((t, s))
    return from_events(out, total)


# ---------------------------------------------------------------- explain
def explain(m, data, name=lambda k: k, hot=lambda k: k):
    """Plain-text timeline of a macro, for sharing and checking."""
    dv, s = data["delay_vars"], data["settings"]
    out = [m["name"]]
    hk = full_hotkey(m, s)
    trig = {"press": "Press", "tap": "Tap", "hold": "Hold", "double": "Double-tap", "release": "Let go of",
            "both": "Press or let go of"}[trigger_of(m)]
    l = layer_by_id(s, m.get("layer"))
    where = next((p["name"] for p in data["profiles"] if p["id"] == m.get("profile")), "Global")
    line = f"{trig} {' + '.join(hot(k) for k in hk)}" if hk else "No hotkey"
    if l and l.get("mode", "hold") != "hold":
        line += f", with layer {l['name']} on"
    out.append(line + f". Works in: {where}.")
    mode = mode_of(m)
    if mode == "conditional":
        def get(i):
            return next((x["name"] for x in data["macros"] if x["id"] == i), "nothing")
        out.append(f"Stick left runs {get(m.get('left'))}; otherwise it runs {get(m.get('right'))}.")
        return "\n".join(out)
    if mode == "script":
        return "\n".join(out + ["", "Runs this script:", "", m.get("script", "")])
    if mode == "flow":
        return "\n".join(out + [""] + (flow_text(m.get("flow"), lambda i: next(
            (x for x in data["macros"] if x["id"] == i), None), hot) or ["No blocks yet."]))
    out.append({"once": "Plays once.", "hold": "Repeats while you hold the button.",
                "toggle": "Repeats until you press again.", "latch": "Keeps its keys down until you press again.",
                "sequence": "Has separate steps for press, hold and release.",
                "staged": "Stage 2 follows if you keep holding or press again in time."}[mode])
    for sk, title in lanes_of(m):
        steps = m.get(sk) or []
        if not steps:
            continue
        lines, down, total = [], {}, 0.0
        for st in steps:
            ty = st["type"]
            if ty in ("delay", "delay_var"):
                total += wait_ms(st, dv)
            elif ty == "press":
                if st["key"] not in down:
                    down[st["key"]] = (total, len(lines))
                    lines.append(None)
            elif ty == "release":
                if st["key"] in down:
                    t0, i = down.pop(st["key"])
                    lines[i] = (t0, f"hold {name(st['key'])} until {_ms(total):g} ms ({_ms(total - t0):g} ms)")
                else:
                    lines.append((total, f"let go of {name(st['key'])}"))
            elif ty == "tap":
                lines.append((total, f"tap {name(st['key'])} for {st.get('hold_ms', 10):g} ms"))
                total += st.get("hold_ms", 10)
            elif ty == "text":
                txt = st.get("text", "")
                lines.append((total, f"type {len(txt)} characters"))
                total += 4 * len(txt)
            elif ty == "mouse_move":
                lines.append((total, f"move the mouse to {st.get('x', 0)}, {st.get('y', 0)}"))
            elif ty == "scroll":
                lines.append((total, f"scroll {st.get('clicks', 1)}"))
        for k, (t0, i) in down.items():
            lines[i] = (t0, f"hold {name(k)} to the end")
        out += ["", f"{title} ({_ms(total):g} ms):"] + [f"  {_ms(t):g} ms: {txt}" for t, txt in lines]
    return "\n".join(out)


# ---------------------------------------------------------------- stick to keys
STICK_DEFAULTS = {"on": False, "stick": "left", "mode": "pwm", "period": 100, "deadzone": 0.2, "full": 0.9,
                  "sectors": 8, "up": "w", "down": "s", "left": "a", "right": "d"}
DIRS8 = (("right",), ("up", "right"), ("up",), ("up", "left"), ("left",), ("down", "left"), ("down",),
         ("down", "right"))


def stick_dirs(x, y, sectors, last=None, hysteresis=8.0):
    """Directions for a stick position. `last` is the previous sector: the stick must cross its edge by a few
    degrees before the direction changes. Returns (sector, directions)."""
    n = 4 if sectors == 4 else 8
    a = math.degrees(math.atan2(y, x)) % 360
    size = 360 / n
    if last is not None and abs((a - last * size + 180) % 360 - 180) <= size / 2 + hysteresis:
        sec = last
    else:
        sec = int(((a + size / 2) % 360) // size)
    return sec, DIRS8[sec * (8 // n)]


def stick_keys(cfg, x, y, t_ms, state):
    """Which keys should be down right now. `state` is a dict kept between calls (empty = stick at rest)."""
    c = {**STICK_DEFAULTS, **cfg}
    if math.hypot(x, y) < c["deadzone"]:
        state.clear()
        return set()
    if c["mode"] == "digital":
        sec, dirs = stick_dirs(x, y, c["sectors"], state.get("sector"))
        state["sector"] = sec
        return {c[d] for d in dirs}
    state.setdefault("t0", t_ms)
    period = max(50, min(200, c["period"]))
    phase = ((t_ms - state["t0"]) % period) / period
    out = set()
    span = max(0.05, c["full"] - c["deadzone"])
    for v, pos, neg in ((x, "right", "left"), (y, "up", "down")):
        duty = (abs(v) - c["deadzone"]) / span
        # very short pulses would be missed by games, so anything under 10% stays off
        if duty >= 1 or (duty >= 0.1 and phase < duty):
            out.add(c[pos] if v > 0 else c[neg])
    return out


# ---------------------------------------------------------------- flick stick
FLICK_DEFAULTS = {"on": False, "counts": 4000, "flick_ms": 100, "edge": 0.9}


class Flick:
    """Stick to mouse turning: pushing the stick out turns that way, rolling it around keeps turning. Only the player's
    own stick movement decides anything."""

    def __init__(self):
        self.active, self.last, self.todo, self.t0, self.done, self.rest = False, 0.0, 0.0, 0.0, 0.0, 0.0

    def tick(self, x, y, t_ms, cfg):
        """Whole mouse counts to move right (left when negative)."""
        c = {**FLICK_DEFAULTS, **cfg}
        mag, ang, deg = math.hypot(x, y), math.degrees(math.atan2(x, y)), 0.0
        if not self.active and mag >= c["edge"]:
            self.active, self.todo, self.t0, self.done = True, ang, t_ms, 0.0
        elif self.active and mag < c["edge"] * 0.8:
            self.active = False
        elif self.active:
            deg += (ang - self.last + 180) % 360 - 180
        self.last = ang
        if self.todo:
            f = min(1.0, (t_ms - self.t0) / max(1, c["flick_ms"]))
            now = self.todo * (1 - (1 - f) ** 2)
            deg += now - self.done
            self.done = now
            if f >= 1:
                self.todo = 0.0
        want = deg / 360 * c["counts"] + self.rest
        n = round(want)
        self.rest = want - n
        return n
