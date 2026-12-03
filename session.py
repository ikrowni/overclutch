"""One sitting with the trainer: what happens when, and how it is drawn. Runs on the stage's own thread. It only listens
to the player's inputs and never sends any."""
import math, random, threading, time
import coach, stage, trainer
from widgets import px, ACCENT, TEXT, MUTED, DIM, OK, WARN, DANGER, key_color

GRADE = {"good": OK, "close": WARN, "off": DANGER}
BEAT = 520.0
LEAD = 4 * BEAT            # three clicks, then the first input lands on the fourth beat
BG, PANEL, GRID = "#0f1012", "#141518", "#1c1e22"
MODE = {"guided": "Follow along", "fade": "Follow along, less help", "own": "Your turn", "memory": "From memory",
        "example": "Watch and listen"}


def ease(x):
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


class Session:
    def __init__(self, lesson, back, inputs, goal, names, sound=True, rumble=True, emit=lambda *a: None, title="",
                 pick=None):
        """back = {button: lane}. emit(kind, data) is called from this thread. pick() gives the next (lesson, back,
        title) for a mixed review."""
        self.lesson, self.back, self.inputs, self.goal, self.names = lesson, back, inputs, goal, names
        self.sound_on, self.rumble_on, self.emit, self.title, self.pick = sound, rumble, emit, title, pick
        self.sound, self.cache = stage.Sound(), {}
        self.lock = threading.Lock()
        self.cmds = []
        self.held, self.flash = set(), {}
        self.phase, self.t0 = "idle", 0.0
        self.clock = self.mode = self.res = None
        self.ev, self.att, self.lazy, self.buzzes = [], None, 0, []
        self.shaped = lesson.shaped()
        self.total = max((n[2] for n in self.shaped), default=0)
        self.note, self.burst, self.cheer, self.last_got = "", None, "", []
        self.count = [0, 0]
        self.error, self._told = None, "idle"

    # ------------------------------------------------------------ from the app
    def do(self, cmd):
        with self.lock:
            self.cmds.append(cmd)

    def live(self):
        return self.phase not in ("idle", "paused") and not self.error

    def failed(self, ex):
        self.error = ex
        self.emit("error", ex)

    def closed(self):
        self.sound.close()

    # ------------------------------------------------------------ running
    def _say(self, notes, lead=0.0, clicks=False, extra=()):
        """Sound for a run, or None when sound is off."""
        if not self.sound_on:
            return None
        key = (tuple(notes), lead, clicks)
        if key not in self.cache:
            if len(self.cache) > 12:
                self.cache.clear()
            items = stage.melody(notes, coach.lanes(self.shaped), lead)
            if clicks:
                items += [(lead - (4 - i) * BEAT, stage.tone(1400 if i else 1050, 60, .22, "tick")) for i in range(1, 4)]
            end = lead + max([n[2] for n in notes] + [0]) + 450
            self.cache[key] = stage.mix(items, end)
        return self.cache[key]

    def _begin(self, phase, now):
        self.t0, self.ev, self.buzzes, self.cheer = now, [], [], ""
        if phase in ("example", "run"):
            step = self.lesson.step
            self.shaped = self.lesson.shaped()
            self.total = max((n[2] for n in self.shaped), default=0)
            quiet = phase == "run" and self.mode == "fade"
            snd = self._say(() if quiet else self.shaped, LEAD, True)
            self.clock = stage.Clock(self.sound, snd)
            if phase == "example" and self.rumble_on:
                last = -999
                for k, p, r, tap in self.shaped:
                    if p - last >= 90:
                        self.buzzes.append((LEAD + p - 25, max(40, min(160, r - p))))      # motors need a moment to spin up
                        last = p
            self.emit("step", step)
        elif phase == "wait":
            self.sound.stop()
            self.shaped = self.lesson.shaped()
            self.total = max((n[2] for n in self.shaped), default=0)
            self.att = coach.Attempts([n[:3] for n in self.shaped])
        self.phase = phase

    def _next(self, now, fresh=False):
        if self.pick and fresh is False:
            got = self.pick()
            if got:
                self.lesson, self.back, self.title = got
        L = self.lesson
        self.mode = L.mode()
        if L.wants_example() and not self.pick:
            L.seen = L.i
            return self._begin("example", now)
        self._begin("run" if self.mode in ("guided", "fade") else "wait", now)

    def _finish(self, got, now):
        L, mode = self.lesson, self.mode
        self.last_got = got
        loose = mode in ("own", "memory") and L.step["speed"] < 1
        self.res = trainer.judge(self.shaped, got, self.goal, L.step["speed"], loose) if got else None
        ok = bool(self.res and self.res["ok"])
        if not got:
            self.lazy += 1
            if self.lazy >= 2:
                self.phase, self.note = "paused", "Paused. Press one of your buttons to go on."
                return
        else:
            self.lazy = 0
        self.count[0] += 1
        self.count[1] += ok
        old = L.step
        what = L.done(ok, mode) if got else ""
        self.cheer = {"up": "Next step", "down": "One step back, to build it up", "passed": "Passed!",
                      "learned": "Learned!"}.get(what, "")
        self.note = "" if not got else coach.advice(self.res, self.res["tol"], self.names) if self.res else \
            "Those weren't the inputs of this move."
        if ok and self.note != "Every press is on time.":
            self.note = "Good. " + self.note
        self.phase, self.t0 = "result", now
        self.sound.stop()
        if ok and got:
            self.burst = now
            if self.sound_on:
                notes = (523.25, 659.25, 783.99) + ((1046.5,) if what in ("passed", "learned", "up") else ())
                self.sound.play(stage.mix([(i * 70, stage.tone(f, 220, .16)) for i, f in enumerate(notes)],
                                          600))
            if self.rumble_on:
                self.inputs.rumble([(.3, 60, 0)] if what == "" else [(.3, 60, 70), (.45, 110, 0)])
        self.emit("try", {"res": self.res, "ok": ok, "mode": mode, "what": what, "step": old, "lesson": L})

    def tick(self, now):
        with self.lock:
            cmds, self.cmds = self.cmds, []
        for c in cmds:
            self._command(c, now)
        ms = now * 1000
        fresh = []
        for t, name, down in self.inputs.read_trace() if self.inputs.trace is not None else ():
            lane = self.back.get(name)
            if lane is None:
                continue
            (self.held.add if down else self.held.discard)(lane)
            if down:
                self.flash[lane] = now
            fresh.append((t, lane, down))
        ph = self.phase
        if ph == "paused" and any(d for _, _, d in fresh):
            self.lazy, self.note = 0, ""
            return self._next(now, True)
        if ph in ("example", "run"):
            t = self.clock.ms()
            while self.buzzes and t >= self.buzzes[0][0]:
                self.inputs.rumble([(.5, self.buzzes.pop(0)[1], 0)])
            if ph == "run":
                self.ev += [(x, k, d) for x, k, d in fresh if t > LEAD - 700]
                if t > LEAD + self.total + 650 and (not self.held or t > LEAD + self.total + 1500):
                    self._finish(self._notes(), now)
            elif t > LEAD + self.total + 700:
                self._next(now, True)
        elif ph == "wait":
            for x, k, d in fresh:
                self.att.feed(x, k, d)
            if self.att.t0 is not None and not self.ev:
                self.ev = [1]
            got = self.att.poll(ms)
            if got:
                self._finish(got, now)
        elif ph == "result":
            hold = 1.5 if self.res and self.res["ok"] else 2.8
            if self.cheer:
                hold += 1.0
            if self.cheer.endswith("!"):              # a good moment to stop: breaks and sleep are part of learning
                if now - self.t0 > hold + 1:
                    self.phase = "paused"
                    self.note = "You know this one now. Press one of your buttons to play it again." if                         self.lesson.d.get("learned") else                         "Well done. Come back tomorrow to lock it in, or press one of your buttons to go on."
                return self._say_phase()
            early = self.lesson.mode() in ("own", "memory") and not self.pick and now - self.t0 > .7 and \
                next((i for i, (_, _, d) in enumerate(fresh) if d), None)
            if early is not None and early is not False:
                self._next(now, True)
                for x, k, d in fresh[early:]:
                    self.att.feed(x, k, d)
            elif now - self.t0 > hold:
                self._next(now)
        elif ph == "replay" and self.clock.ms() > self.total + 500:
            self.phase, self.note = "paused", "Press one of your buttons to go on."
        self._say_phase()

    def _say_phase(self):
        if self.phase != self._told:
            self._told = self.phase
            self.emit("phase", self.phase)

    def _notes(self):
        ev = sorted(self.ev, key=lambda e: e[0])
        downs = [e for e in ev if e[2]]
        if not downs:
            return []
        t0 = downs[0][0]
        return coach.notes_from_events([(t - t0, k, d) for t, k, d in ev if t >= t0])

    def _command(self, c, now):
        L = self.lesson
        if c == "start":
            self.lazy, self.note = 0, ""
            self._next(now, True)
        elif c == "pause":
            self.sound.stop()
            self.phase, self.note = "paused", "Paused. Press one of your buttons to go on."
        elif c == "example":
            self.mode = L.mode()
            self._begin("example", now)
        elif c in ("target", "mine"):
            got = [(k, p, r, r - p <= trainer.TAP_MAX) for k, p, r in self.last_got]
            t0 = min((n[1] for n in got), default=0)
            notes = self.shaped if c == "target" else [(k, p - t0, r - t0, x) for k, p, r, x in got]
            if notes:
                self.sound.stop()
                keep, self.sound_on = self.sound_on, True
                self.replay = (c, notes)
                self.clock = stage.Clock(self.sound, self._say(notes))
                self.sound_on = keep
                self._begin("replay", now)
        elif c in ("next", "back") and not self.pick:
            L.goto(L.i + (1 if c == "next" else -1))
            L.seen = None
            self.emit("moved", None)
            if self.phase != "idle":
                self._next(now, True)
        elif isinstance(c, tuple) and c[0] == "sound":
            self.sound_on = c[1]
            if not c[1]:
                self.sound.stop()
        elif isinstance(c, tuple) and c[0] == "rumble":
            self.rumble_on = c[1]
        elif isinstance(c, tuple) and c[0] == "goal":
            self.goal = c[1]

    # ------------------------------------------------------------ drawing
    def draw(self, p, now):
        w, h = p.w, p.h
        p.clear(BG)
        self._head(p, w, now)
        lanes = coach.lanes(self.shaped)
        top, bot = px(74), h - px(44)
        if not lanes:
            return
        row = (bot - top) / len(lanes)
        Y = {k: top + (i + .5) * row for i, k in enumerate(lanes)}
        lx = px(176)
        for i, k in enumerate(lanes):
            p.box(px(12), top + i * row + px(3), w - px(24), row - px(6), px(6), PANEL)
        {"example": self._highway, "run": self._highway, "replay": self._replay}.get(self.phase, self._chart)(
            p, w, lanes, Y, row, lx, top, bot, now)
        # lane names, on top of everything that slides under them
        for k in lanes:
            y, on, col = Y[k], k in self.held, key_color(k)
            f = max(0.0, 1 - (now - self.flash.get(k, -9)) / .22)
            if self.phase == "example" or (self.phase == "replay" and self.replay[0] == "target"):
                t = self.clock.ms() - (LEAD if self.phase == "example" else 0)
                on = any(n[0] == k and n[1] <= t <= max(n[2], n[1] + 90) for n in self.shaped)
            hh = min(row / 2 - px(6), px(19))
            p.box(px(20), y - hh, px(138), 2 * hh, px(7), col if on else "#22252a", None if on else "#30333a")
            if f > 0 and not on:
                p.box(px(20), y - hh, px(138), 2 * hh, px(7), col, None, alpha=.45 * f)
            p.text(px(24), y - hh, px(130), 2 * hh, self.names(k), 13, "#101113" if on else TEXT, align="center", bold=True)
        self._foot(p, w, h, now)
        if self.phase == "result" and self.cheer and now - self.t0 > .5:
            x = ease((now - self.t0 - .5) / .3)
            big = self.cheer.endswith("!")
            tw, th = px(330), px(64)
            p.box(lx + (w - lx - tw) / 2, (top + bot - th) / 2, tw, th, px(10), "#1b1d21", OK if big else "#363940", .96 * x,
                  px(1.5), x)
            p.text(lx + (w - lx - tw) / 2, (top + bot - th) / 2, tw, th, self.cheer, 24 if big else 16,
                   OK if big else TEXT, x, "center", True)
        if self.burst and now - self.burst < .7:
            x = ease((now - self.burst) / .7)
            p.box(px(2) , px(2), w - px(4), h - px(4), px(8), None, OK, alpha=0, width=px(2), line_alpha=(1 - x) * .9)
            for i, k in enumerate(lanes):
                p.dot(lx, Y[k], px(10) + x * px(34), None, OK, (1 - x) * .7, px(2))

    def _head(self, p, w, now):
        L = self.lesson
        p.text(px(20), px(10), w * .5, px(26), self.title, 17, TEXT, bold=True)
        s = L.step
        p.text(px(20), px(36), w * .5, px(22), L.name() + ("" if self.pick else f"  ·  {self._need()}"), 13, MUTED)
        n = len(L.steps)
        gap = min(px(30), (w * .42) / max(1, n))
        x0, y = w - px(26) - gap * (n - 1), px(22)
        here = n if L.d.get("learned") else L.i
        for i in range(n):
            x = x0 + i * gap
            if i:
                p.line(x - gap + px(7), y, x - px(7), y, OK if i <= here else "#2a2d33", .8, px(2))
            if i < here:
                p.dot(x, y, px(5), OK)
            elif i == here:
                pulse = .5 + .5 * math.sin(now * 4) if self.live() else 1
                p.dot(x, y, px(8) + pulse * px(1.5), None, ACCENT, .35 + .4 * pulse, px(1.5))
                p.dot(x, y, px(5), ACCENT)
            else:
                p.dot(x, y, px(4), "#2a2d33")
        st = self.phase
        text = {"idle": "", "paused": "Paused", "result": "", "replay": "Listen"}.get(
            st, MODE["example"] if st == "example" else MODE.get(self.mode, ""))
        if text:
            p.text(w - px(266), px(36), px(250), px(22), text, 13, ACCENT, align="right", bold=True)

    def _need(self):
        s, L = self.lesson.step, self.lesson
        left = s["need"] - sum(L.recent)
        if L.d.get("learned"):
            return "Learned"
        if L.d.get("passed") and s["k"] == "memory":
            return "Passed. Come back tomorrow"
        return f"{left} more good {'try' if left == 1 else 'tries'}"

    def _bar(self, p, x, y, w, hh, col, tap, alpha=1.0, line=None):
        if tap:
            r = min(hh, px(13))
            p.dot(x, y, r, col if not line else None, line, alpha, px(1.5))
            if not line:
                p.dot(x, y, r * .42, "#ffffff", None, .55 * alpha)
        else:
            p.box(x, y - hh, max(px(8), w), 2 * hh, min(hh, px(8)), None if line else col, line, alpha, px(1.5))
            if not line:
                p.box(x + px(2), y - hh + px(2), max(px(4), w - px(4)), hh * .7, min(hh * .35, px(5)), "#ffffff", None,
                      .13 * alpha)

    def _highway(self, p, w, lanes, Y, row, lx, top, bot, now):
        t = self.clock.ms() - LEAD
        span = max(1300.0, min(2600.0, self.total * .9 + 500))
        pps = (w - lx - px(20)) / span
        fade = self.phase == "run" and self.mode == "fade"
        hh = min(row * .3, px(17))
        p.clip(px(160), top, w - px(174), bot - top)
        # beats: the three clicks, then the start
        for i in range(1, 5):
            at = (i - 4) * BEAT
            x = lx + (at - t) * pps
            if lx - px(6) <= x <= w:
                p.line(x, top, x, bot, ACCENT if i == 4 else "#3a3d45", .5 if i == 4 else .6, px(1.5) if i == 4 else 1)
        for k, a, r, tap in self.shaped:
            x0, x1 = lx + (a - t) * pps, lx + (r - t) * pps
            if x1 < lx - px(80) or x0 > w:
                continue
            col, al = key_color(k), 1.0
            if fade:
                al = max(0.0, min(1.0, (x0 - lx - (w - lx) * .42) / ((w - lx) * .2)))
            playing = a <= t <= max(r, a + 90)
            if not tap and x0 < lx and x1 > lx and not fade:         # what's left of a hold
                p.box(lx - px(1), Y[k] - hh - px(3), x1 - lx + px(4), 2 * hh + px(6), px(9), col, None, .22)
            if x1 < lx:
                al *= max(0.0, 1 - (lx - x1) / px(70)) * .6
            if not tap and x0 < lx < x1:
                self._bar(p, lx, Y[k], x1 - lx, hh, col, False, al)
            else:
                self._bar(p, x0, Y[k], x1 - x0, hh, col, tap, al)
            if playing and not fade and t - a < 260:
                g = ease((t - a) / 260)
                p.dot(lx, Y[k], hh + g * px(22), None, col, (1 - g) * .8, px(2))
        p.unclip()
        p.line(lx, top, lx, bot, "#ffffff", .35, px(2))
        for k in lanes:
            on = k in self.held or self.phase == "example" and any(
                n[0] == k and n[1] <= t <= max(n[2], n[1] + 90) for n in self.shaped)
            p.dot(lx, Y[k], px(9), key_color(k) if on else BG, key_color(k), 1.0, px(2))
        if t < -BEAT * .05 and self.phase:
            n = 3 - int((t + LEAD) // BEAT - 1) if t + LEAD >= BEAT else 0
            if 1 <= n <= 3:
                f = ((t + LEAD) % BEAT) / BEAT
                p.text(lx, top, w - lx, bot - top, str(n), 64, TEXT, (1 - f) * .55, "center", True)

    def _axis(self, w, lx, spans):
        hi = max([b for _, b in spans] + [200.0])
        lo = min([a for a, _ in spans] + [0.0])
        k = (w - lx - px(100)) / (hi - lo)
        return lambda t: lx + px(18) + (t - lo) * k

    def _replay(self, p, w, lanes, Y, row, lx, top, bot, now):
        kind, notes = self.replay
        X = self._axis(w, lx, [(n[1], n[2]) for n in self.shaped] + [(n[1], n[2]) for n in notes])
        hh = min(row * .28, px(15))
        for k, a, r, tap in self.shaped:
            self._bar(p, X(a), Y[k], X(r) - X(a), hh, None, tap, .6, line="#50545d")
        t = self.clock.ms()
        for k, a, r, tap in notes:
            if k in Y and t >= a:
                self._bar(p, X(a), Y[k], (X(min(r, t)) - X(a)), hh, key_color(k), tap, .95)
        p.line(X(min(t, self.total)), top, X(min(t, self.total)), bot, ACCENT, .9, px(2))

    def _chart(self, p, w, lanes, Y, row, lx, top, bot, now):
        res = self.res if self.phase in ("result", "paused") else None
        hidden = self.phase == "wait" and self.mode == "memory"
        spans = [(n[1], n[2]) for n in self.shaped]
        if res:
            spans += [n["hit"] for n in res["notes"] if n["hit"]] + [(a, b) for _, a, b in res["extra"]]
        X = self._axis(w, lx, spans)
        hh = min(row * .28, px(15))
        if not hidden:
            for k, a, r, tap in self.shaped:
                self._bar(p, X(a), Y[k] - (hh * .62 if res else 0), X(r) - X(a), hh * (.55 if res else 1), None, tap, .9,
                          line="#50545d")
        if res:
            show = ease((now - self.t0) / .45) if self.phase == "result" else 1.0
            edge = lx + (w - lx) * show
            p.clip(px(160), top, edge - px(160), bot - top)
            for n in res["notes"]:
                y = Y[n["lane"]]
                if not n["hit"]:
                    p.text(X(n["press"]) + px(12), y - px(2), px(90), px(18), "missed", 12, DANGER)
                    continue
                a, b = n["hit"]
                free = any(s[3] and s[0] == n["lane"] and abs(s[1] - n["press"]) < 60 for s in self.shaped)
                self._bar(p, X(a), y + hh * .62, X(b) - X(a), hh * .55, GRADE[n["grade"]], free)
                if n["grade"] != "good":
                    d = max((n["dp"], n["dr"]), key=abs)
                    p.text(max(X(b), X(a)) + px(14), y + hh * .62 - px(9), px(120), px(18),
                           f"{abs(d):.0f} ms {'late' if d > 0 else 'early'}", 11, MUTED)
            for k, a, b in res["extra"]:
                if k in Y:
                    self._bar(p, X(a), Y[k] + hh * .62, X(b) - X(a), hh * .55, None, False, 1.0, line=DANGER)
            p.unclip()
        elif self.phase == "wait":
            if self.att and self.att.t0 is not None:
                ms = time.perf_counter() * 1000 - self.att.t0
                k = X(1) - X(0)
                for lane, a, b in coach.notes_from_events(self.att.events):
                    if any(d == lane for d in self.held) and b >= max((e[0] for e in self.att.events), default=0):
                        b = ms
                    if lane in Y:
                        self._bar(p, X(a), Y[lane], max(0, (b - a) * k), hh * .6, key_color(lane), False, .85)
            else:
                f = .55 + .35 * math.sin(now * 3)
                if self.mode == "memory":
                    p.text(lx, top, w - lx - px(20), bot - top, "Play it from memory", 20, TEXT, f, "center", True)

    def _foot(self, p, w, h, now):
        y = h - px(38)
        if self.phase == "result" and self.res:
            x = ease((now - self.t0) / .5)
            s = self.res["score"]
            col = OK if self.res["ok"] else WARN if s >= 50 else DANGER
            p.box(px(20), y + px(12), px(138), px(6), px(3), "#22252a")
            p.box(px(20), y + px(12), max(px(6), px(138) * s / 100 * x), px(6), px(3), col)
            p.text(px(176), y, px(70), px(30), f"{round(s * x)}%", 17, col, bold=True)
            p.text(px(240), y, w - px(260), px(30), self.note, 13, TEXT)
        else:
            p.text(px(20), y, w - px(40), px(30), self.note if self.phase in ("paused", "result") else
                   "Three clicks, then go" if self.phase == "run" and self.clock and self.clock.ms() < LEAD else
                   "Play it whenever you're ready" if self.phase == "wait" and self.att and self.att.t0 is None else
                   "Press Start. Watch it once, follow along, then play it yourself." if self.phase == "idle" else "", 14,
                   TEXT if self.phase in ("wait", "idle") else MUTED)
