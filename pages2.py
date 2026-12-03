"""Practice page, the flow editor, risk notes and the local control switch. Mixed into App."""
import copy, os, secrets, threading, time, tkinter as tk, uuid, winsound
import api, coach, desktop, engine, logic, registry
import widgets as W
from widgets import (BG, CARD, CARD_HI, LINE, LINE_HI, TEXT, MUTED, DIM, OK, WARN, DANGER, F, ICONS, px, pretty, label,
                     entry, Btn, Toggle, Dropdown, Badges, key_color, hotkey_text, rrect, mix)

PAD = ["gamepad_" + n for n in ("a", "b", "x", "y", "lb", "rb", "lt", "rt", "l3", "r3", "start", "select", "dpad_up",
                                "dpad_down", "dpad_left", "dpad_right")]
STICK_TEXT = {f"gamepad_{s}_{d}": f"{n} stick {d}" for s, n in (("ls", "Left"), ("rs", "Right"))
              for d in ("up", "down", "left", "right")}
TIER_COLOR = {"low": "gray", "medium": "blue", "high": "amber", "banned": "rose"}
GRADE = {"good": OK, "close": WARN, "off": DANGER}


def input_name(k):
    return STICK_TEXT.get(k) or (hotkey_text(k) if k.startswith("gamepad_") else pretty(k) if len(k) > 1 else k.upper())


def input_options():
    return [("--", "Controller")] + [(input_name(k), k) for k in PAD] + [("--", "Sticks")] + \
        [(t, k) for k, t in STICK_TEXT.items()] + [("--", "Keys & mouse")] + \
        [(input_name(k), k) for k in engine.OUTPUT_KEYS]


class GhostRoll(tk.Canvas):
    """The reference as outlines, with the last attempt drawn over it."""

    def __init__(self, parent, ref, res, name):
        self.ref, self.res, self.name = ref, res, name
        self.order = coach.lanes(ref)
        self.row = px(32)
        super().__init__(parent, height=px(34) + max(1, len(self.order)) * self.row, bg=CARD, highlightthickness=0)
        self.bind("<Configure>", lambda e: self.draw())

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        rrect(self, 0, 0, w - 1, h - 1, px(6), fill="#0f1012", outline="#222429")
        notes = self.res["notes"] if self.res else []
        extra = self.res["extra"] if self.res else []
        spans = [(p, r) for _, p, r in self.ref] + [n["hit"] for n in notes if n["hit"]] + [(p, r) for _, p, r in extra]
        lo, hi = min([0] + [a for a, _ in spans]), max([1] + [b for _, b in spans])
        lx, rx, top = px(150), w - px(70), px(10)

        def X(t):
            return lx + (t - lo) / max(1, hi - lo) * (rx - lx)
        bottom = top + len(self.order) * self.row
        step = next((s for s in (5, 10, 20, 50, 100, 200, 500, 1000, 2000) if s / (hi - lo) * (rx - lx) >= px(60)), 5000)
        t = 0
        while t <= hi:
            self.create_line(X(t), top, X(t), bottom, fill="#1a1b1e")
            self.create_text(X(t), bottom + px(12), text=f"{t:g} ms" if t else "0", fill=DIM, font=F["small"])
            t += step
        for i, k in enumerate(self.order):
            self.create_text(px(14), top + (i + .5) * self.row, text=self.name(k), fill=MUTED, font=F["small"], anchor="w")

        def bar(k, a, b, dy, hh, **kw):
            y = top + (self.order.index(k) + .5) * self.row + dy
            rrect(self, X(a), y - hh, max(X(a) + px(4), X(b)), y + hh, min(hh, px(4)), **kw)
            return y
        for k, p, r in self.ref:
            bar(k, p, r, px(-6), px(5), fill="#202227", outline="#50545d")
        for n in notes:
            if not n["hit"]:
                y = bar(n["lane"], n["press"], n["release"], px(-6), px(5), fill="", outline=DANGER)
                self.create_text(max(X(n["release"]), X(n["press"]) + px(4)) + px(6), y, text="missed", fill=DANGER,
                                 font=F["small"], anchor="w")
                continue
            a, b = n["hit"]
            y = bar(n["lane"], a, b, px(7), px(5), fill=GRADE[n["grade"]], outline="")
            if n["grade"] != "good":
                d = max((n["dp"], n["dr"]), key=abs)
                self.create_text(max(X(b), X(a) + px(4)) + px(6), y, text=f"{d:+.0f}", fill=MUTED, font=F["small"],
                                 anchor="w")
        for k, p, r in extra:
            bar(k, p, r, px(7), px(5), fill="", outline=DANGER)


class Trend(tk.Canvas):
    """Score of each attempt, oldest first. Hover for the numbers."""

    def __init__(self, parent, rows):
        super().__init__(parent, height=px(130), bg=CARD, highlightthickness=0)
        self.rows, self.pts = rows[-50:], []
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Motion>", lambda e: self.draw(e.x))
        self.bind("<Leave>", lambda e: self.draw())

    def draw(self, at=None):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        lx, rx, top, bot = px(40), w - px(14), px(22), h - px(12)

        def Y(v):
            return bot - v / 100 * (bot - top)
        for v in (0, 50, 100):
            self.create_line(lx, Y(v), rx, Y(v), fill="#202227")
            self.create_text(lx - px(8), Y(v), text=f"{v}%", fill=DIM, font=F["small"], anchor="e")
        n = len(self.rows)
        pts = [(lx + (i + .5) / n * (rx - lx), Y(r["score"])) for i, r in enumerate(self.rows)]
        if n > 1:
            self.create_line(*[c for p in pts for c in p], fill=W.ACCENT, width=2)
        near = min(range(n), key=lambda i: abs(pts[i][0] - at)) if n and at is not None else None
        for i, (x, y) in enumerate(pts):
            r = px(5 if i == near else 4)
            W.disc(self, x, y, r - 1, W.ACCENT, CARD, px(2))
        if near is not None:
            r = self.rows[near]
            self.create_text(rx, px(10), anchor="e", fill=TEXT, font=F["small"], text=f"Attempt {near + 1} of {n}: "
                             f"{r['score']}%, {r['mae']:.1f} ms off on average")


class Phase2Pages:
    # ------------------------------------------------------------------ set-up and live updates
    def init_phase2(self):
        self.policy = registry.load_policy(self._here())
        self._risk_seen = set()
        self.prac = {"src": None, "on": False, "rec": False, "att": None, "res": None, "note": "", "bpm": 0}
        self.prac_ui = None
        self.init_trainer()
        self.server = None
        try:                  # left over from a feature that was removed
            os.remove(os.path.join(self._data_dir(), "clipboard.bin"))
        except OSError:
            pass
        if self.store.data["settings"].get("api_on"):
            self._api(True, quiet=True)

    def phase2_tick(self):
        self._prac_tick()

    def phase2_stop(self):
        self._tr_stop()
        self._prac_stop(False)
        self._api(False, quiet=True)

    # ------------------------------------------------------------------ practice
    def _prac_data(self):
        return self.store.data.setdefault("practice", {"refs": [], "maps": {}, "runs": {}, "tol": 8})

    def _prac_sources(self):
        out = [(r["name"], r["id"]) for r in self._prac_data()["refs"]]
        ms = [(m["name"], m["id"]) for m in self.store.data["macros"] if m["type"] not in ("conditional", "flow")
              and self.profile_filter in ("all", m.get("profile"))
              and coach.notes_from_steps(self._prac_steps(m), self.store.data["delay_vars"])]
        return ([("--", "My recordings")] + out if out else []) + ([("--", "Macros")] + ms if ms else [])

    @staticmethod
    def _prac_steps(m):
        return [s for sk, _ in logic.lanes_of(m) for s in m.get(sk) or []]

    def _prac_ref(self):
        """(notes, default button for each lane)"""
        src = self.prac["src"]
        r = next((x for x in self._prac_data()["refs"] if x["id"] == src), None)
        if r:
            return [tuple(n) for n in r["notes"]], {}
        m = self.store.get(src)
        if not m:
            return [], {}
        return coach.notes_from_steps(self._prac_steps(m), self.store.data["delay_vars"]), self._mappings(m)

    def _prac_map(self, notes, default):
        pd = self._prac_data()
        mine = pd["maps"].get(self.prac["src"], {})
        if self._prac_dev() == "pad":
            return self._prac_pad_map(notes, default)
        return {k: mine.get(k) or default.get(k, k) for k in coach.lanes(notes)}

    def page_free(self):
        sc, body = self.new_scroll()
        pd, pr = self._prac_data(), self.prac
        src = self._prac_sources()
        ids = [v for l, v in src if l != "--"]
        if pr["src"] not in ids:
            pr.update(src=ids[0] if ids else None, res=None)
        head = self.header(body, "Practice", "Play the inputs yourself and see how close your timing is. Overclutch sends "
                                             "nothing while you practise.")
        go = Btn(head, "Stop" if pr["on"] else "Start practising", ICONS["stop" if pr["on"] else "play"],
                 lambda: self._prac_stop() if self.prac["on"] else self._prac_start(), "primary", width=px(180))
        go.pack(side="right", anchor="s")
        if not pr["on"]:
            Btn(head, "Record my own", None, lambda: self._prac_start(rec=True)).pack(side="right", anchor="s", padx=px(8))
        self._prac_tabs(body, True)
        row = tk.Frame(body, bg=BG)
        row.pack(fill="x", pady=(0, px(12)))
        if not ids:
            label(body, "Nothing to practise yet. Record your own, or make a macro first.", F["body"], DIM).pack(anchor="w")
            self.prac_ui = None
            return
        label(row, "Play with", F["body"], MUTED).pack(side="left", padx=(0, px(8)))
        Dropdown(row, self._prac_dev(), [("Controller", "pad"), ("Keyboard & mouse", "keys")], self._prac_set_dev, width=160,
                 small=True).pack(side="left", padx=(0, px(20)))
        label(row, "Copy", F["body"], MUTED).pack(side="left", padx=(0, px(8)))
        Dropdown(row, pr["src"], src, self._prac_pick, width=300, small=True).pack(side="left")
        row = tk.Frame(body, bg=BG)
        row.pack(fill="x", pady=(0, px(12)))
        label(row, "On time means within", F["body"], MUTED).pack(side="left", padx=(0, px(8)))
        Dropdown(row, pd["tol"], [(f"{t} ms", t) for t in (4, 8, 12, 17, 25, 40)], self._prac_tol, width=90,
                 small=True).pack(side="left")
        label(row, "Metronome", F["body"], MUTED).pack(side="left", padx=(px(20), px(8)))
        Dropdown(row, pr["bpm"], [("Off", 0)] + [(f"{b} per minute", b) for b in (60, 80, 100, 120, 150, 180)],
                 lambda v: pr.update(bpm=v), width=140, small=True).pack(side="left")
        if any(r["id"] == pr["src"] for r in pd["refs"]):
            Btn(row, "Delete recording", None, self._prac_delete, "ghost", small=True).pack(side="right")
        status = label(body, "", F["semi"], MUTED, anchor="w")
        status.pack(fill="x", pady=(0, px(10)))
        out = tk.Frame(body, bg=BG)
        out.pack(fill="x")
        self.prac_ui = {"status": status, "out": out}
        self._prac_draw()
        self._prac_buttons(body, self._prac_map(*self._prac_ref()))

    def _prac_buttons(self, body, mp):
        label(body, "Your buttons", F["caps"], MUTED).pack(anchor="w", pady=(px(18), px(8)))
        box = tk.Frame(body, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        box.pack(fill="x")
        opts = input_options()
        for k, v in mp.items():
            r = tk.Frame(box, bg=CARD)
            r.pack(fill="x", padx=px(14), pady=px(6))
            label(r, input_name(k), F["semi"], width=24, anchor="w").pack(side="left")
            Dropdown(r, v, opts, lambda val, k=k: (self._prac_button(k, val), self.refresh()), width=240, small=True,
                     label_fn=lambda x: input_name(x) if x else "Not set").pack(side="left")
            Btn(r, "Press to set", None, lambda k=k: self._prac_stop(False) or self._tr_stop() or self.capture_combo(
                f"Button for {input_name(k)}", "Press it on your controller or keyboard.",
                lambda got, k=k: (self._prac_button(k, got[0]), self.go("practice")), max_keys=1), "ghost",
                small=True).pack(side="left", padx=px(8))

    def _prac_pick(self, v):
        self._prac_stop(False)
        self.prac.update(src=v, res=None)
        self.go("practice")

    def _prac_tol(self, v):
        self._prac_data()["tol"] = v
        self.prac["res"] = None
        self.store.save()
        self._prac_draw()

    def _prac_button(self, lane, v):
        if self._prac_dev() == "pad":
            self._prac_pads()[lane] = v
        else:
            self._prac_data()["maps"].setdefault(self.prac["src"], {})[lane] = v
        self.store.save()

    def _prac_delete(self):
        pd, src = self._prac_data(), self.prac["src"]
        self._prac_stop(False)
        pd["refs"] = [r for r in pd["refs"] if r["id"] != src]
        pd["runs"].pop(src, None)
        pd["maps"].pop(src, None)
        self.store.save()
        self.go("practice")

    def _prac_start(self, rec=False):
        if self.rec:
            return
        notes, _ = self._prac_ref()
        if not rec and not notes:
            return
        self.executor.suspended = True       # macros stay off, so only the player's own inputs count
        self.executor.stop_all()
        self.inputs.start_trace()
        self.prac.update(on=True, rec=rec, res=None, att=coach.Attempts([] if rec else notes, 1200 if rec else 600))
        if self.prac["bpm"]:
            threading.Thread(target=self._metronome, args=(self.prac["att"],), daemon=True).start()
        self.go("practice")

    def _metronome(self, att):
        nxt = time.perf_counter()
        while self.prac["on"] and self.prac["att"] is att and self.prac["bpm"]:
            winsound.Beep(900, 30)
            nxt = max(nxt + 60 / self.prac["bpm"], time.perf_counter())
            while time.perf_counter() < nxt and self.prac["att"] is att:
                time.sleep(0.005)

    def _prac_stop(self, redraw=True):
        if not self.prac["on"]:
            return
        self.prac.update(on=False, rec=False, att=None)
        self.inputs.trace = None
        self.executor.suspended = False
        if redraw and self.view == "practice":
            self.go("practice")

    def _prac_tick(self):
        pr = self.prac
        if not pr["on"] or self.tr_stage:
            return
        notes, default = self._prac_ref()
        back = {}
        if not pr["rec"]:
            for lane, b in self._prac_map(notes, default).items():
                if b:
                    back.setdefault(b, lane)
        for t, name, down in self.inputs.read_trace():
            # clicks on Overclutch itself are not part of a take
            lane = (None if name in ("mouse_left", "mouse_right") and self.inputs.fg_exe in self._own_exes() else name) \
                if pr["rec"] else back.get(name)
            if lane:
                pr["att"].feed(t, lane, down)
        got = pr["att"].poll(time.perf_counter() * 1000)
        if got:
            self._prac_done(notes, got)

    @staticmethod
    def _own_exes():
        import sys
        return (os.path.basename(sys.executable),)

    def _prac_done(self, notes, got):
        pr, pd = self.prac, self._prac_data()
        if pr["rec"]:
            t0 = got[0][1]
            r = {"id": f"r_{uuid.uuid4().hex[:8]}", "name": "My take " + time.strftime("%b %d, %H:%M"),
                 "notes": [[k, round(p - t0, 2), round(e - t0, 2)] for k, p, e in got[:500]]}
            pd["refs"] = [r] + pd["refs"][:29]
            self._prac_stop(False)
            pr.update(src=r["id"], res=None)
            self.store.save()
            self.toast(f"Saved with {len(got)} presses", OK)
            return self.go("practice") if self.view == "practice" else None
        res = coach.score(notes, got, pd["tol"])
        if not res:
            return
        pr["res"] = res
        runs = pd["runs"].setdefault(pr["src"], [])
        runs.append({"t": int(time.time()), "score": res["score"], "mae": round(res["mae"], 2),
                     "std": round(res["std"], 2), "tol": pd["tol"]})
        del runs[:-50]
        self.store.save()
        self._prac_draw()

    def _prac_draw(self):
        ui, pr, pd = self.prac_ui, self.prac, self._prac_data()
        if not ui or not ui["out"].winfo_exists():
            return
        notes, _ = self._prac_ref()
        res = pr["res"]
        unset = [k for k, v in self._prac_map(*self._prac_ref()).items() if not v]
        ui["status"].configure(fg=TEXT if pr["on"] else MUTED, text=(
            "Recording: play your inputs, then stop for a second." if pr["rec"] else
            "Listening. Play it as often as you like; every try is scored." if pr["on"] else
            "First set a button for: " + ", ".join(input_name(k) for k in unset) if unset else
            "Press Start, then play the inputs in your game or right here." + (
                " Controller ready." if self._prac_dev() == "pad" and self.inputs.controller is not None else
                " No controller found." if self._prac_dev() == "pad" else "")))
        for w in ui["out"].winfo_children():
            w.destroy()
        box = tk.Frame(ui["out"], bg=CARD, highlightthickness=1, highlightbackground=LINE)
        box.pack(fill="x")
        GhostRoll(box, notes, res, input_name).pack(fill="x", padx=px(14), pady=px(12))
        lg = tk.Frame(box, bg=CARD)
        lg.pack(fill="x", padx=px(14), pady=(0, px(10)))
        for col, t in (("#50545d", "Target"), (OK, "On time"), (WARN, "Close"), (DANGER, "Off, missed or extra")):
            c = tk.Canvas(lg, width=px(10), height=px(10), bg=CARD, highlightthickness=0)
            c.create_rectangle(0, 0, px(10), px(10), fill=col, outline="")
            c.pack(side="left")
            label(lg, t, F["small"], MUTED).pack(side="left", padx=(px(6), px(16)))
        if res:
            label(ui["out"], coach.advice(res, pd["tol"], input_name), F["semi"], TEXT).pack(anchor="w", pady=px(12))
            stats = tk.Frame(ui["out"], bg=CARD, highlightthickness=1, highlightbackground=LINE)
            stats.pack(fill="x")
            for n, (name, val) in enumerate((("Score", f"{res['score']}%"), ("Average error", f"{res['mae']:.1f} ms"),
                                             ("Spread", f"{res['std']:.1f} ms"), ("Missed", res["missed"]),
                                             ("Extra", len(res["extra"])))):
                stats.grid_columnconfigure(n, weight=1, uniform="s")
                c = tk.Frame(stats, bg=CARD)
                c.grid(row=0, column=n, sticky="w", padx=px(14), pady=px(12))
                label(c, name, F["small"], MUTED).pack(anchor="w")
                label(c, str(val), F["h2"]).pack(anchor="w")
        runs = [r for r in pd["runs"].get(pr["src"], []) if r.get("tol") == pd["tol"]]
        if runs:
            label(ui["out"], "Your scores", F["caps"], MUTED).pack(anchor="w", pady=(px(18), px(8)))
            box = tk.Frame(ui["out"], bg=CARD, highlightthickness=1, highlightbackground=LINE)
            box.pack(fill="x")
            Trend(box, runs).pack(fill="x", padx=px(14), pady=px(10))

    # ------------------------------------------------------------------ flow editor
    def _flow_panel(self, body, m):
        box = tk.Frame(body, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        box.pack(fill="x")
        inner = tk.Frame(box, bg=CARD)
        inner.pack(fill="x", padx=px(16), pady=px(14))
        label(inner, "Blocks", F["h2"]).pack(anchor="w")
        label(inner, "Runs from top to bottom. Use it to play other macros in order, wait for something, or choose "
                     "between them.", F["small"], DIM).pack(anchor="w", pady=(0, px(10)))
        self._flow_list(inner, m, m.setdefault("flow", []), 0)

    def _flow_saved(self):
        self.store.save()
        self.refresh()

    def _flow_list(self, parent, m, blocks, depth):
        for i, b in enumerate(blocks):
            self._flow_block(parent, m, blocks, i, b, depth)
        add = Btn(parent, "Add block", ICONS["add"], None, "dashed", small=True)
        kinds = [k for k in logic.BLOCKS if depth < logic.MAX_DEPTH or k not in ("if", "repeat")]

        def put(k):
            blocks.append(logic.new_block(k))
            self._flow_saved()
        add.command = lambda: W.popup_menu(add, [(logic.BLOCKS[k], lambda k=k: put(k)) for k in kinds])
        add.pack(anchor="w", pady=(px(4), px(2)))

    def _flow_block(self, parent, m, blocks, i, b, depth):
        k = b.get("b")
        wrap = tk.Frame(parent, bg=CARD_HI, highlightthickness=1, highlightbackground=LINE)
        wrap.pack(fill="x", pady=px(3))
        r = tk.Frame(wrap, bg=CARD_HI)
        r.pack(fill="x", padx=px(10), pady=px(6))
        label(r, logic.BLOCKS.get(k, k), F["semi"], MUTED, width=11, anchor="w").pack(side="left")

        def upd(reload=True, **kv):
            if all(b.get(x) == v for x, v in kv.items()):
                return
            b.update(kv)
            self.store.save()
            if reload:
                self.refresh()

        def num(d, key, unit, lo, hi, whole=True):
            def commit(v):
                try:
                    n = max(lo, min(hi, float(v)))
                except ValueError:
                    return
                n = int(n) if whole or n == int(n) else n
                if n != d.get(key) and n == n:
                    d[key] = n
                    self.store.save()
            entry(r, d.get(key, 0), width=6, on_commit=commit).pack(side="left", ipady=px(4))
            if unit:
                label(r, unit, F["small"], DIM).pack(side="left", padx=px(6))

        def word(d, key, width=10):
            def commit(v):
                v = v.strip()[:40]
                if v and v != d.get(key):
                    d[key] = v
                    self.store.save()
            entry(r, d.get(key, ""), width=width, on_commit=commit, justify="left").pack(side="left", ipady=px(4),
                                                                                         padx=(0, px(6)))

        def cond():
            c = b.setdefault("cond", logic.new_cond())
            ck = c.get("k")

            def kind(v):
                if v != ck:
                    b["cond"] = logic.new_cond(v)
                    self._flow_saved()
            if ck in ("held", "not_held"):
                Dropdown(r, c.get("key"), [o for o in input_options() if o[1] not in STICK_TEXT and o[1] != "Sticks"],
                         lambda v: (c.update(key=v), self.store.save()), width=150, small=True,
                         label_fn=input_name).pack(side="left", padx=(0, px(6)))
            Dropdown(r, ck, self.cond_options(), kind, width=150, small=True).pack(side="left", padx=(0, px(6)))
            if ck == "var":
                word(c, "var")
                Dropdown(r, c.get("op"), list(logic.COMPARE), lambda v: (c.update(op=v), self.store.save()), width=80,
                         small=True).pack(side="left", padx=(0, px(6)))
                num(c, "value", "", -1e6, 1e6)
            elif ck == "app":
                word(c, "exe", 20)
            elif ck == "pixel":
                self.pixel_fields(r, c, num, self._flow_saved)
        if k == "clip":
            ids = [(x["name"], x["id"]) for x in self.store.data["macros"] if x["id"] != m["id"]]
            Dropdown(r, b.get("macro"), ids, lambda v: upd(macro=v, reload=False), width=280, small=True,
                     label_fn=lambda v: next((n for n, x in ids if x == v), "Pick a macro")).pack(side="left")
        elif k == "tap":
            Dropdown(r, b.get("key"), [(pretty(x) if len(x) > 1 else x.upper(), x) for x in engine.OUTPUT_KEYS],
                     lambda v: upd(key=v, reload=False), width=180, small=True, label_fn=input_name).pack(side="left")
            label(r, "hold", F["small"], DIM).pack(side="left", padx=px(8))
            num(b, "hold_ms", "ms", 0, 60000, False)
        elif k == "wait":
            num(b, "ms", "ms", 0, 600000, False)
        elif k == "until":
            cond()
            label(r, "at most", F["small"], DIM).pack(side="left", padx=px(6))
            num(b, "ms", "ms", 0, 600000)
        elif k == "if":
            cond()
        elif k == "repeat":
            how = b.get("how", "times")
            Dropdown(r, how, [("a number of times", "times"), ("while the hotkey is held", "held"), ("while", "cond")],
                     lambda v: upd(how=v), width=190, small=True).pack(side="left", padx=(0, px(6)))
            if how == "times":
                num(b, "n", "times", 1, 100000)
            elif how == "cond":
                cond()
        elif k == "set":
            Dropdown(r, b.get("op"), [("add", "add"), ("set to", "set")], lambda v: upd(op=v, reload=False), width=90,
                     small=True).pack(side="left", padx=(0, px(6)))
            num(b, "value", "for", -1e6, 1e6)
            word(b, "var")
        elif k == "stop":
            label(r, "Ends the whole flow", F["small"], DIM).pack(side="left")

        def move(d):
            if 0 <= i + d < len(blocks):
                blocks[i], blocks[i + d] = blocks[i + d], blocks[i]
                self._flow_saved()
        Btn(r, "", ICONS["delete"], lambda: (blocks.pop(i), self._flow_saved()), "ghost", small=True).pack(side="right")
        Btn(r, "", ICONS["down"], lambda: move(1), "ghost", small=True).pack(side="right")
        Btn(r, "", ICONS["up"], lambda: move(-1), "ghost", small=True).pack(side="right")
        for key, title in (("body", None), ("other", "Otherwise")):
            if key in b:
                if title:
                    label(wrap, title, F["semi"], MUTED).pack(anchor="w", padx=px(10))
                inn = tk.Frame(wrap, bg=CARD_HI)
                inn.pack(fill="x", padx=(px(28), px(10)), pady=(0, px(6)))
                self._flow_list(inn, m, b[key], depth + 1)

    # ------------------------------------------------------------------ risk
    def risk(self, p):
        return registry.risk_of(self.policy, p, [m for m in self.store.data["macros"] if m.get("profile") == p["id"]])

    def _fired(self, m):
        """Called on the input thread when a macro starts."""
        pid = m.get("profile")
        if pid not in self._risk_seen:
            self._risk_seen.add(pid)
            self.events.put(("call", lambda: self._risk_warn(pid, m)))

    def _risk_warn(self, pid, m):
        p = self.store.profile(pid)
        if not p or p.get("risk_ack"):
            return
        tier, g = self.risk(p)
        if tier in ("high", "banned") and (tier == "banned" or registry.macro_actions(m) > 1):
            text = f"{g['name']}: {g['summary']}"
            self.log(text)
            if tier == "banned":         # the rest is on the game's card, without a pop-up in the middle of a match
                try:
                    self.tray.notify("This game doesn't allow macros online", text)
                except Exception:
                    pass
        else:
            self._risk_seen.discard(pid)

    def _risk_row(self, parent, p):
        tier, g = self.risk(p)
        if p.get("kind") == "app" and not g["name"]:
            return
        r = tk.Frame(parent, bg=CARD)
        r.pack(fill="x", pady=(px(14), 0))
        Badges(r, [(registry.TIER_TEXT[tier], TIER_COLOR[tier])]).pack(side="left")
        tx = g["summary"] if g["name"] else "No rules on file. Check the game's own rules before playing online."
        label(r, tx, F["small"], MUTED, wraplength=px(720), justify="left").pack(side="left", padx=px(10))
        r = tk.Frame(parent, bg=CARD)
        r.pack(fill="x", pady=(px(8), 0))

        def one(v):
            p["one_action"] = v
            self.store.save()
            self.after(250, lambda: self.view == "profiles" and self.refresh())
        Toggle(r, p.get("one_action"), one).pack(side="left")
        t = label(r, "One action per press", F["small"], MUTED, cursor="question_arrow")
        t.pack(side="left", padx=px(8))
        W.Tooltip(t, "Each press of a hotkey does the next single thing in its macro, and nothing more. "
                     "Flows and stick pickers don't run.")
        if tier == "banned":
            ack = p.get("risk_ack")
            Btn(r, "Remind me" if ack else "Don't remind me", None, lambda: (
                p.update(risk_ack=not ack), self.store.save(), self.refresh()), "ghost", small=True).pack(side="right")
        if g["source"]:
            Btn(r, "Read the rule", None, lambda: os.startfile(g["source"]), "ghost", small=True).pack(side="right")

    def _copy(self, t, private=False):
        try:
            desktop.set_text(t, private)
            self.toast("Copied", OK)
        except OSError as ex:
            self.toast(str(ex), DANGER)

    # ------------------------------------------------------------------ desktop steps
    DESKTOP_STEPS = (("Open or switch to app", {"type": "launch", "path": "", "args": ""}),
                     ("Open web link", {"type": "open_url", "url": "https://"}),
                     ("Move window", {"type": "window", "do": "left"}))

    def desktop_step_fields(self, parent, s, upd):
        ty = s["type"]

        def text(key, width=40):
            entry(parent, s.get(key, ""), width=width, justify="left",
                  on_commit=lambda v: v != s.get(key) and upd(**{key: v})).pack(side="left", ipady=px(5))
        if ty == "launch":
            text("path")

            def browse():
                p = tk.filedialog.askopenfilename(parent=self, title="Pick a program", filetypes=[("Programs", "*.exe")])
                if p:
                    upd(path=os.path.normpath(p))
            Btn(parent, "Browse…", None, browse, "ghost", small=True).pack(side="left", padx=px(6))
        elif ty == "open_url":
            text("url", 48)
        else:
            opts = list(desktop.WINDOW_MOVES)
            Dropdown(parent, s.get("do"), opts, lambda v: upd(do=v), width=220,
                     small=True, label_fn=lambda v: next((l for l, x in opts if x == v), "Pick one")).pack(side="left")

    # ------------------------------------------------------------------ local control
    def _api(self, on, quiet=False):
        s = self.store.data["settings"]
        if self.server:
            self.server.stop()
            self.server = None
        if on:
            s.setdefault("api_token", secrets.token_hex(16))
            srv = api.Server(s["api_token"], api.make_handler(self.store, self.executor, self.inputs),
                             s.get("api_port", api.PORT))
            try:
                srv.start()
                self.server = srv
            except OSError as ex:
                self.log(f"Local control couldn't start: {ex}")
                if not quiet:
                    self.toast("Local control couldn't start: the port is in use", DANGER)
        return self.server is not None

    def api_rows(self, row, b):
        s = self.store.data["settings"]
        r = row(b, "Local control", "Lets a Stream Deck, Touch Portal or a script on this PC run your macros. Other "
                "computers and websites can't reach it.", True)

        def flip(v):
            s["api_on"] = self._api(v)
            self.store.save()
            self.after(250, lambda: self.view == "settings" and self.refresh())
        Toggle(r, s.get("api_on"), flip).pack(side="right")
        if s.get("api_on"):
            r = row(b, f"ws://127.0.0.1:{s.get('api_port', api.PORT)}", "Programs send the token first. Anyone with it can "
                    "run your macros, so keep it to yourself.")
            Btn(r, "Copy token", None, lambda: self._copy(s["api_token"], True), small=True).pack(side="right")

            def fresh():
                s["api_token"] = secrets.token_hex(16)
                self._api(True)
                self.store.save()
                self.toast("New token made. Old one no longer works", OK)
            Btn(r, "New token", None, fresh, "ghost", small=True).pack(side="right", padx=px(8))
