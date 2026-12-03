"""The Practice page's trainer. Mixed into App."""
import collections, copy, random, time, tkinter as tk
import coach, stage, trainer
import widgets as W
from session import Session
from widgets import BG, CARD, LINE, TEXT, MUTED, DIM, OK, WARN, F, ICONS, px, label, Btn, Toggle, Dropdown


class TrainerPages:
    def init_trainer(self):
        self.tr, self.tr_stage, self.tr_ui = None, None, None

    def _tr_data(self, src=None):
        d = self._prac_data().setdefault("train", {})
        return d if src is None else d.setdefault(src, {})

    def _tr_opt(self, k):
        return self._prac_data().get("tr_" + k, {"goal": 25, "sound": True, "rumble": True}[k])

    def _tr_set(self, k, v):
        self._prac_data()["tr_" + k] = v
        self.store.save()
        if self.tr:
            self.tr.do((k, v))

    def _tr_lesson(self, src):
        """(lesson, {button: lane}, name) or None. The lesson works on its own copy; results come back as events."""
        keep = self.prac["src"]
        self.prac["src"] = src
        try:
            notes, default = self._prac_ref()
            mp = self._prac_map(notes, default)
        finally:
            self.prac["src"] = keep
        if not notes or not all(mp.values()) or len(set(mp.values())) < len(mp):
            return None
        m = self.store.get(src) or next((r for r in self._prac_data()["refs"] if r["id"] == src), None)
        return trainer.Lesson(notes, copy.deepcopy(self._tr_data(src))), {b: k for k, b in mp.items()}, m["name"] if m else ""

    # ------------------------------------------------------------------ page
    def page_practice(self, **kw):
        if self._prac_data().get("free") or self.prac["on"]:
            return self.page_free()
        from pages2 import input_name
        self._tr_stop()
        sc, body = self.new_scroll()
        pr, src = self.prac, self._prac_sources()
        ids = [v for l, v in src if l != "--"]
        if pr["src"] not in ids:
            pr.update(src=ids[0] if ids else None, res=None)
        head = self.header(body, "Practice", "Learn to do a macro by hand. Overclutch sends nothing while you practise.")
        self._prac_tabs(body, False)
        if not ids:
            label(body, "Nothing to practise yet. Make a macro first, or record one under Free practice.", F["body"],
                  DIM).pack(anchor="w")
            return
        row = tk.Frame(body, bg=BG)
        row.pack(fill="x", pady=(0, px(12)))
        label(row, "Learn", F["body"], MUTED).pack(side="left", padx=(0, px(8)))
        Dropdown(row, pr["src"], src, self._prac_pick, width=280, small=True).pack(side="left", padx=(0, px(20)))
        label(row, "with", F["body"], MUTED).pack(side="left", padx=(0, px(8)))
        Dropdown(row, self._prac_dev(), [("Controller", "pad"), ("Keyboard & mouse", "keys")], self._prac_set_dev, width=160,
                 small=True).pack(side="left")
        notes, default = self._prac_ref()
        mp = self._prac_map(notes, default)
        got = self._tr_lesson(pr["src"])
        ui = self.tr_ui = {"body": body}
        if not got:
            unset = [input_name(k) for k, v in mp.items() if not v]
            label(body, "First set a button for: " + ", ".join(unset) if unset else
                  "Two inputs use the same button. Give each its own below.", F["semi"], WARN).pack(anchor="w", pady=px(8))
        else:
            L, back, title = got
            self.tr = Session(L, back, self.inputs, self._tr_opt("goal"), lambda k: input_name(mp.get(k, k))
                              if mp.get(k, k) != k and self._prac_dev() == "pad" else input_name(k),
                              self._tr_opt("sound"), self._tr_opt("rumble"), self._tr_event, title)
            self.tr.src = pr["src"]
            n = len(coach.lanes(L.notes))
            st = self.tr_stage = stage.Stage(body, self.tr, px(118) + max(2, n) * px(min(64, max(46, 300 // max(1, n)))))
            st.pack(fill="x")
            r = tk.Frame(body, bg=BG)
            r.pack(fill="x", pady=(px(12), 0))
            ui["go"] = Btn(r, "Start", ICONS["play"], self._tr_toggle, "primary", width=px(130))
            ui["go"].pack(side="left")
            for t, c in (("Show me", "example"), ("Hear the move", "target"), ("Hear my try", "mine")):
                Btn(r, t, None, lambda c=c: self._tr_do(c), small=True).pack(side="left", padx=(px(8), 0))
            Btn(r, "Skip step", None, lambda: self.tr and self.tr.do("next"), "ghost", small=True).pack(side="right")
            Btn(r, "Step back", None, lambda: self.tr and self.tr.do("back"), "ghost", small=True).pack(side="right")
            if L.fast:
                label(body, f"Made for hands: the macro presses {input_name(L.fast)} twice within {L.gap:.0f} ms. A finger "
                      f"needs about {trainer.FINGER:.0f} ms, so the lesson leaves that much time. The move may come out a "
                      "little different in your game.", F["small"], DIM, wraplength=px(560), justify="left").pack(
                    anchor="w", pady=(px(12), 0))
            box = tk.Frame(body, bg=CARD, highlightthickness=1, highlightbackground=LINE)
            box.pack(fill="x", pady=(px(16), 0))
            i = tk.Frame(box, bg=CARD)
            i.pack(fill="x", padx=px(14), pady=px(10))
            label(i, "On time means within", F["body"], MUTED).pack(side="left", padx=(0, px(8)))
            Dropdown(i, self._tr_opt("goal"), list(trainer.GOALS), lambda v: self._tr_set("goal", v), width=150,
                     small=True).pack(side="left")
            for t, k in (("Sound", "sound"), ("Rumble", "rumble")):
                label(i, t, F["body"], MUTED).pack(side="left", padx=(px(22), px(8)))
                Toggle(i, self._tr_opt(k), lambda v, k=k: self._tr_set(k, v)).pack(side="left")
        ui["info"] = tk.Frame(body, bg=BG)
        ui["info"].pack(fill="x")
        self._tr_info()
        self._prac_buttons(body, mp)

    def _prac_tabs(self, body, free):
        r = tk.Frame(body, bg=BG)
        r.pack(fill="x", pady=(0, px(14)))
        for t, v in (("Trainer", False), ("Free practice", True)):
            def pick(v=v):
                if v != free:
                    self._prac_stop(False)
                    self._tr_stop()
                    self._prac_data()["free"] = v
                    self.go("practice")
            Btn(r, t, None, pick, "normal" if v == free else "ghost", small=True).pack(side="left", padx=(0, px(6)))

    def _tr_info(self):
        from pages2 import Trend, input_name
        f = self.tr_ui["info"]
        for w in f.winfo_children():
            w.destroy()
        d = self._tr_data(self.prac["src"]) if self.prac["src"] else {}
        tries = [t for t in d.get("tries", []) if isinstance(t, dict)]
        if tries:
            label(f, "Your tries without help", F["caps"], MUTED).pack(anchor="w", pady=(px(18), px(8)))
            box = tk.Frame(f, bg=CARD, highlightthickness=1, highlightbackground=LINE)
            box.pack(fill="x")
            Trend(box, tries).pack(fill="x", padx=px(14), pady=px(10))
            miss = d.get("hard") or {}
            if miss:
                k = max(miss, key=miss.get)
                label(f, f"Hardest for you: {input_name(k)}", F["small"], DIM).pack(anchor="w", pady=(px(6), 0))
        rows = [(n, i, self._tr_data().get(i) or {}) for n, i in self._prac_sources() if n != "--"]
        rows = [x for x in rows if x[2].get("count") or x[2].get("passed")]
        if rows:
            hd = tk.Frame(f, bg=BG)
            hd.pack(fill="x", pady=(px(18), px(8)))
            label(hd, "Your moves", F["caps"], MUTED).pack(side="left")
            if sum(1 for x in rows if x[2].get("passed")) >= 2:
                Btn(hd, "Mixed practice", None, self._tr_mixed, small=True).pack(side="right")
            box = tk.Frame(f, bg=CARD, highlightthickness=1, highlightbackground=LINE)
            box.pack(fill="x")
            for n, (name, i, x) in enumerate(rows[:30]):
                if n:
                    tk.Frame(box, bg=LINE, height=1).pack(fill="x", padx=px(14))
                r = tk.Frame(box, bg=CARD)
                r.pack(fill="x", padx=px(14), pady=px(7))
                label(r, name, F["semi"]).pack(side="left")
                st = self._tr_status(x)
                Btn(r, "Open", None, lambda i=i: self._prac_pick(i), "ghost", small=True).pack(side="right")
                label(r, st, F["small"], OK if x.get("learned") else WARN if trainer.due(x) else MUTED).pack(
                    side="right", padx=px(12))

    @staticmethod
    def _tr_status(x):
        return trainer.status({**x, "tries": x.get("count")})

    # ------------------------------------------------------------------ running
    def _tr_on(self):
        return bool(self.tr and self.inputs.trace is not None and self.tr_stage)

    def _tr_open(self):
        if self.rec or not self.tr:
            return False
        if not self._tr_on():
            self.executor.suspended = True       # macros stay off, so only the player's own inputs count
            self.executor.stop_all()
            self.inputs.start_trace()
        return True

    def _tr_toggle(self):
        if not self._tr_open():
            return
        run = self.tr.phase in ("idle", "paused")
        self.focus_set()                         # so Space or Enter doesn't press a button on the page
        self.tr.do("start" if run else "pause")
        self._tr_go(run)

    def _tr_do(self, c):
        if self._tr_open():
            self.focus_set()
            self.tr.do(c)
            self._tr_go(True)

    def _tr_go(self, running):
        b = (self.tr_ui or {}).get("go")
        if b and b.winfo_exists():
            b.set(text="Pause" if running else "Continue", icon=ICONS["stop" if running else "play"])

    def _tr_stop(self):
        st, self.tr_stage = self.tr_stage, None
        if st is not None:
            st.halt()
        if self.tr:
            self.tr = None
            if not self.prac["on"]:
                self.inputs.trace = None
                self.executor.suspended = False

    def _tr_event(self, kind, data):
        """From the stage's thread."""
        s = self.tr
        self.events.put(("call", lambda: self._tr_handle(s, kind, data)))

    def _tr_handle(self, s, kind, data):
        if s is None or s is not self.tr:
            return
        if kind == "error":
            return self.toast("The trainer had to stop on this PC. Free practice still works", WARN)
        if kind == "phase":
            return self._tr_go(data not in ("idle", "paused"))
        if kind == "moved":
            d = self._tr_data(s.src)
            d.update(copy.deepcopy(s.lesson.d), **{k: d[k] for k in ("tries", "count", "hard") if k in d})
            return self.store.save()
        if kind != "try":
            return
        src, L = getattr(data["lesson"], "src", s.src), data["lesson"]
        d = self._tr_data(src)
        own = {k: d[k] for k in ("tries", "count", "hard") if k in d}
        d.clear()
        d.update(copy.deepcopy({k: v for k, v in L.d.items() if k not in ("tries", "count", "hard")}), **own)
        d["count"] = d.get("count", 0) + 1
        res = data["res"]
        if res:
            if data["mode"] in ("own", "memory", "fade"):
                d.setdefault("tries", []).append({"t": int(time.time()), "score": res["score"], "mae": round(res["mae"], 1)})
                del d["tries"][:-50]
            h = d.setdefault("hard", {})
            for n in res["notes"]:
                if not n["hit"] or n["grade"] != "good":
                    h[n["lane"]] = h.get(n["lane"], 0) + 1
        self.store.save()
        if data["what"]:
            self._tr_info()
        if data["what"] == "learned":
            self.toast(f"You've learned {s.title}", OK)

    def _tr_mixed(self):
        """One try of each passed move in turn, in random order: harder now, but it sticks better."""
        pool = [i for n, i in self._prac_sources() if n != "--" and (self._tr_data().get(i) or {}).get("passed")]
        ready = {}
        for i in pool:
            x = self._tr_lesson(i)
            if x:
                L, back, name = x
                L.src = i
                L.goto(len(L.steps) - 1)
                ready[i] = x
        if len(ready) < 2:
            return
        bag = []

        def pick():
            if not bag:
                bag.extend(ready)
                random.shuffle(bag)
            return ready[bag.pop()]
        s = self.tr
        if not s or not self._tr_open():
            return
        s.pick = pick
        s.lesson, s.back, s.title = pick()
        self.scroll.canvas.yview_moveto(0)
        self._tr_do("start")
