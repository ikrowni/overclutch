"""Macro trainer: turns a macro's inputs into a lesson that teaches the player to do them by hand. Pure logic, no input
is ever sent. Why it works this way: reports/Macro trainer research.md"""
import math, time
import coach

TAP = 90.0          # a hold shorter than this (ms) is a quick tap: only the press has to be on time
TAP_MAX = 160.0     # longest press that still counts as a tap
FINGER = 110.0      # quickest a finger can press the same button again (ms)
CHORD = 25.0        # presses this close together feel like one
COMFY = 350.0       # gap between presses that a beginner can follow
PASS = 80           # score a try needs
WAIT = 16 * 3600    # a move counts as learned once it still works this long after it was passed
GOALS = (("Strict (17 ms)", 17), ("Normal (25 ms)", 25), ("Easy (40 ms)", 40), ("Relaxed (60 ms)", 60))


def groups(notes):
    """Presses that happen together, as [[note index, ...], ...]."""
    out = []
    for i in sorted(range(len(notes)), key=lambda i: notes[i][1]):
        g = out[-1] if out else None
        if g and notes[i][1] - notes[g[0]][1] <= CHORD and notes[i][0] not in [notes[j][0] for j in g]:
            g.append(i)
        else:
            out.append([i])
    return out


def by_hand(notes):
    """The same move with gaps a hand can manage: (notes, button that was too quick or None, its gap in ms). A macro may
    press one button twice within 20 ms; a finger can't, so everything after that point is moved later."""
    out, shift, last, who, small = [], 0.0, {}, None, FINGER
    cuts = []                                # (from this time on, shift by this much in all)
    for k, p, _ in sorted(notes, key=lambda n: n[1]):
        if k in last:
            gap = p + shift - last[k]
            if 0 <= gap < FINGER - .5:
                if p - (last[k] - shift) < small:
                    who, small = k, p - (last[k] - shift)
                shift += FINGER - gap
                cuts.append((p, shift))
        last[k] = p + shift

    def move(t):
        return t + next((s for at, s in reversed(cuts) if t >= at), 0.0)
    for k, p, r in notes:
        a, b = move(p), move(r)
        nxt = min((move(q) for j, q, _ in notes if j == k and q > p), default=1e9)
        out.append((k, a, max(a, min(b, nxt - 20))))
    return sorted(out, key=lambda n: (n[1], n[0])), who, small


def ladder(notes):
    """Speeds to practise at, slow to fast."""
    gs = groups(notes)
    gaps = [notes[b[0]][1] - notes[a[0]][1] for a, b in zip(gs, gs[1:])]
    low = max(.15, min([1.0] + [g / COMFY for g in gaps if g > 0]))
    n = min(4, math.ceil(math.log(1 / low) / math.log(1.45))) if low < .9 else 0
    return [low * (1 / low) ** (i / n) for i in range(n)] + [1.0] if n else [1.0]


def parts(notes):
    """How many press groups each growing part of a long move has. Short and medium moves are learned whole."""
    gs = groups(notes)
    if len(gs) < 7:
        return []
    out, at = [], 0
    while len(gs) - at > 5:
        at = max(range(at + 3, min(at + 5, len(gs) - 2) + 1),
                 key=lambda i: notes[gs[i][0]][1] - notes[gs[i - 1][0]][1])
        out.append(at)
    return out[:4]


def shape(notes, speed=1.0, upto=None):
    """Notes as they are played at a speed: [(lane, press, release, tap?)], from 0. upto = only the first press groups."""
    notes = list(notes)
    if upto:
        gs = groups(notes)
        if upto < len(gs):
            stop = notes[gs[upto][0]][1]
            notes = [(k, p, min(r, max(stop, p + 20))) for k, p, r in (notes[i] for g in gs[:upto] for i in g)]
    t0 = min((n[1] for n in notes), default=0)
    out = []
    for k, p, r in sorted(notes, key=lambda n: (n[1], n[0])):
        tap = r - p < TAP
        a = (p - t0) / speed
        out.append((k, a, a + (min(r - p, 60.0) if tap else (r - p) / speed), tap))
    return out


def judge(shaped, got, goal, speed=1.0, loose=False):
    """Grade a try. Slow tries are graded on rhythm: the whole try may be a bit faster or slower (loose)."""
    tol = max(goal, min(90.0, goal / speed))
    free = {i for i, n in enumerate(shaped) if n[3]}
    best = None
    for f in (1.0, .93, 1.07, .86, 1.14) if loose else (1.0,):
        ref = [(k, p * f, p * f + (r - p) * (1 if t else f)) for k, p, r, t in shaped]
        res = coach.score(ref, got, tol, 1.5, free, TAP_MAX)
        if res and (best is None or (res["score"], -res["mae"]) > (best["score"], -best["mae"])):
            best = res
    if best:
        best["tol"] = tol
        best["ok"] = best["score"] >= PASS and not best["missed"] and not best["extra"]
    return best


class Lesson:
    """The steps for one move and where the player is. `d` is saved with the app's data."""

    def __init__(self, notes, d, now=None):
        self.d = d
        self.notes, self.fast, self.gap = by_hand([tuple(n) for n in notes])
        sp = ladder(self.notes)
        st = [{"k": "part", "speed": sp[0], "upto": n, "need": 2, "of": 3} for n in parts(self.notes)]
        st.append({"k": "learn", "speed": sp[0], "upto": None, "need": 2, "of": 3})
        st += [{"k": "speed", "speed": s, "upto": None, "need": 2, "of": 3} for s in sp[1:]]
        st.append({"k": "fade", "speed": 1.0, "upto": None, "need": 2, "of": 3})
        st.append({"k": "memory", "speed": 1.0, "upto": None, "need": 3, "of": 5})
        self.steps = st
        sig = [round(x) for n in notes for x in n[1:]]
        if d.get("sig") != sig:              # the macro changed: start again
            d.clear()
            d["sig"] = sig
        self.review = due(d, now)
        self.seen = None                     # step whose example was already played
        self.turn = 0
        self.recent, self.bad = [], 0

    @property
    def i(self):
        v = self.d.get("step", 0)
        return max(0, min(len(self.steps) - 1, v if isinstance(v, int) else 0))

    @property
    def step(self):
        return {**self.steps[-1], "k": "review", "need": 2, "of": 3} if self.review else self.steps[self.i]

    def shaped(self):
        s = self.step
        return shape(self.notes, s["speed"], s["upto"])

    def mode(self):
        """guided = follow along, fade = the notes disappear early, own = your turn, memory = nothing shown."""
        k = self.step["k"]
        return "guided" if k in ("part", "learn") or (k == "speed" and self.turn % 2 == 0) else \
            "own" if k == "speed" else "fade" if k == "fade" else "memory"

    def wants_example(self):
        """Listening to a move first helps its rhythm, but hearing it before every try makes you depend on it."""
        return self.seen != self.i and self.mode() in ("guided", "fade")

    def name(self):
        s = self.step
        k = s["k"]
        pct = f"{s['speed'] * 100:.0f}%"
        if k == "part":
            return f"First {s['upto']} inputs at {pct} speed"
        if k == "learn":
            return f"The whole move at {pct} speed" if len(self.steps) > 3 else "Learn the move"
        if k == "speed":
            return "Full speed" if s["speed"] >= 1 else f"{pct} speed"
        return {"fade": "Less help", "memory": "From memory", "review": "Do you still know it?"}[k]

    def goto(self, i):
        self.d["step"] = max(0, min(len(self.steps) - 1, i))
        self.review, self.recent, self.bad, self.turn = False, [], 0, 0

    def done(self, ok, mode, now=None):
        """Note a finished try. Returns "", "up", "down", "passed" or "learned"."""
        now = now or time.time()
        self.turn += 1
        if mode == "guided" and self.step["k"] == "speed":
            return ""                        # these show the way; only your own tries count
        s = self.step
        self.recent = (self.recent + [bool(ok)])[-s["of"]:]
        self.bad = 0 if ok else self.bad + 1
        if sum(self.recent) >= s["need"]:
            if s["k"] == "review":
                self.d["learned"], self.review, self.recent = now, False, []
                return "learned"
            if s["k"] == "memory":
                first = not self.d.get("passed")
                self.d.setdefault("passed", now)
                self.recent, self.bad = [], 0
                return "passed" if first else ""
            self.goto(self.i + 1)
            return "up"
        if self.bad >= 4:
            if s["k"] == "review":
                self.d.pop("passed", None)
                self.d.pop("learned", None)
                self.goto(len(self.steps) - 2)
                return "down"
            if self.i:
                self.goto(self.i - 1)
                return "down"
            self.bad = 0
        return ""


def due(d, now=None):
    p = d.get("passed")
    return bool(p) and not d.get("learned") and (now or time.time()) - p >= WAIT


def status(d, steps=0):
    if d.get("learned"):
        return "Learned"
    if due(d):
        return "Check if you still know it"
    if d.get("passed"):
        return "Passed. Come back tomorrow to lock it in"
    return f"Step {d.get('step', 0) + 1}" + (f" of {steps}" if steps else "") if d.get("tries") else "Not started"
