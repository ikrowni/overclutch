"""Practice mode: compare the player's own inputs with a reference. Nothing here sends input."""
import statistics

NEVER = 200.0      # a press further than this from its note (ms) is a miss plus an extra press
STICK_NAMES = tuple(f"gamepad_{s}_{d}" for s in ("ls", "rs") for d in ("up", "down", "left", "right"))


def stick_names(lx, ly, rx, ry, held=(), on=0.55, off=0.45):
    """Stick directions as button names, with some slack so a resting thumb doesn't flicker."""
    out = set()
    for s, x, y in (("ls", lx, ly), ("rs", rx, ry)):
        for d, v in (("right", x), ("left", -x), ("up", y), ("down", -y)):
            n = f"gamepad_{s}_{d}"
            if v > (off if n in held else on):
                out.add(n)
    return out


def notes_from_events(events):
    """[(lane, press ms, release ms)] from (t, lane, down) events. A key still down at the end lasts to the last
    event."""
    down, out, end = {}, [], 0.0
    for t, lane, d in sorted(events, key=lambda e: e[0]):
        end = max(end, t)
        if d:
            down.setdefault(lane, t)
        elif lane in down:
            out.append((lane, down.pop(lane), t))
    out += [(lane, t, max(end, t)) for lane, t in down.items()]
    return sorted(out, key=lambda n: (n[1], n[0]))


def notes_from_steps(steps, dv):
    import logic
    ev, total = logic.to_events(steps, dv)
    out = notes_from_events([(t, s["key"], s["type"] == "press") for t, s in ev if s["type"] in ("press", "release")]
                            + [(total, "", False)])
    return out


def lanes(notes):
    return list(dict.fromkeys(n[0] for n in notes))


def _match(ref, got, shift):
    """Pair notes of one lane in order, at least total distance. Returns [(ref index, got index)]."""
    n, m = len(ref), len(got)
    cost = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        cost[i][0] = i * NEVER
    for j in range(1, m + 1):
        cost[0][j] = j * NEVER
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d = abs(got[j - 1][1] - shift - ref[i - 1][1])
            cost[i][j] = min(cost[i - 1][j] + NEVER, cost[i][j - 1] + NEVER,
                             cost[i - 1][j - 1] + (d if d <= NEVER else 3 * NEVER))
    out, i, j = [], n, m
    while i and j:
        d = abs(got[j - 1][1] - shift - ref[i - 1][1])
        if d <= NEVER and abs(cost[i][j] - (cost[i - 1][j - 1] + d)) < 1e-6:
            out.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif abs(cost[i][j] - (cost[i - 1][j] + NEVER)) < 1e-6:
            i -= 1
        else:
            j -= 1
    return out[::-1]


def _pairs(ref, got, shift):
    out = []
    for lane in lanes(ref):
        ri = [k for k, n in enumerate(ref) if n[0] == lane]
        gi = [k for k, n in enumerate(got) if n[0] == lane]
        out += [(ri[a], gi[b]) for a, b in _match([ref[k] for k in ri], [got[k] for k in gi], shift)]
    return out


def score(ref, got, tol, rel=1.0, free=(), tap_max=0.0):
    """Grade an attempt. Times are measured from the best overall alignment, so reacting late doesn't count, only
    the rhythm does. rel = how much looser letting go may be; free = notes where only the press counts, if it is
    no longer than tap_max. Returns a dict, or None when there's nothing to grade."""
    if not ref or not got:
        return None
    best = None
    # try lining up the attempt on every same-key pair, keep whichever explains it best
    starts = {g[1] - r[1] for r in ref[:4] for g in got[:6] if r[0] == g[0]} or {got[0][1] - ref[0][1]}
    for shift in starts:
        for _ in range(2):
            pairs = _pairs(ref, got, shift)
            if pairs:
                shift = statistics.median(got[g][1] - ref[r][1] for r, g in pairs)
        key = (len(pairs), -sum(abs(got[g][1] - shift - ref[r][1]) for r, g in pairs))
        if best is None or key > best[0]:
            best = (key, shift, pairs)
    _, shift, pairs = best
    by = dict(pairs)
    notes, errs, good = [], [], 0
    for k, (lane, p, r) in enumerate(ref):
        if k not in by:
            notes.append({"lane": lane, "press": p, "release": r, "hit": None})
            continue
        _, gp, gr = got[by[k]]
        dp, dr = gp - shift - p, gr - shift - r
        if k in free:
            dr = max(0.0, gr - gp - tap_max)
        errs += [dp] if k in free else [dp, dr]
        good += (abs(dp) <= tol) + (abs(dr) <= tol * rel)
        worst = max(abs(dp), abs(dr) / rel)
        notes.append({"lane": lane, "press": p, "release": r, "hit": (gp - shift, gr - shift), "dp": dp, "dr": dr,
                      "grade": "good" if worst <= tol else "close" if worst <= 2 * tol else "off"})
    used = set(by.values())
    extra = [(g[0], g[1] - shift, g[2] - shift) for k, g in enumerate(got) if k not in used and
             g[0] in set(lanes(ref))]
    missed = len(ref) - len(by)
    total = 2 * (len(ref) + len(extra))
    return {"score": round(100 * good / total), "notes": notes, "extra": extra, "missed": missed,
            "mae": sum(map(abs, errs)) / len(errs) if errs else 0.0,
            "std": statistics.pstdev(errs) if errs else 0.0}


def advice(res, tol, name=lambda k: k):
    """The one thing most worth fixing, in plain words."""
    if res["missed"]:
        lane = next(n["lane"] for n in res["notes"] if not n["hit"])
        return f"You missed {res['missed']} press{'es' if res['missed'] > 1 else ''}, starting with {name(lane)}."
    if res["extra"]:
        return f"{len(res['extra'])} extra press{'es' if len(res['extra']) > 1 else ''}, starting with " \
               f"{name(res['extra'][0][0])}."
    worst = max(res["notes"], key=lambda n: max(abs(n["dp"]), abs(n["dr"])))
    dp, dr = worst["dp"], worst["dr"]
    if max(abs(dp), abs(dr)) <= tol:
        return "Every press is on time."
    if abs(dp) >= abs(dr):
        return f"{name(worst['lane'])} at {worst['press']:.0f} ms: press {abs(dp):.0f} ms {'sooner' if dp > 0 else 'later'}."
    return f"{name(worst['lane'])} at {worst['press']:.0f} ms: let go {abs(dr):.0f} ms {'sooner' if dr > 0 else 'later'}."


class Attempts:
    """Cuts a live stream of (t, lane, down) into attempts. One starts at the first press and ends once nothing has
    happened for `quiet` ms with every key up, or after a hard limit."""

    def __init__(self, ref, quiet=600):
        self.length = max((n[2] for n in ref), default=0)
        # a pause inside the reference must not end the attempt
        ends = sorted((n[1], n[2]) for n in ref)
        gap, last = 0, None
        for p, r in ends:
            if last is not None:
                gap = max(gap, p - last)
            last = r if last is None else max(last, r)
        self.quiet = max(quiet, gap + 300)
        self.events, self.down, self.t0, self.last = [], set(), None, None

    def feed(self, t, lane, is_down):
        if self.t0 is None:
            if not is_down:
                return          # a key let go from before the attempt
            self.t0 = t
        (self.down.add if is_down else self.down.discard)(lane)
        self.events.append((t - self.t0, lane, is_down))
        self.last = t

    def poll(self, now):
        """The finished attempt's notes, or None while it's still going."""
        if self.t0 is None:
            return None
        done = not self.down and now - self.last >= self.quiet
        if not done and now - self.t0 < self.length * 2 + 4000:
            return None
        notes = notes_from_events(self.events)
        self.events, self.down, self.t0, self.last = [], set(), None, None
        return notes
