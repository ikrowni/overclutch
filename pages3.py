"""Optional extras: Lua scripts, screen colors, local AI drafts, AutoHotkey export. All off
until switched on in Settings. Mixed into App."""
import os, threading, time, tkinter as tk
from tkinter import filedialog
import ahk, ai, desktop, engine, logic, script
import widgets as W
from widgets import (CARD, CARD_HI, FIELD, LINE, LINE_HI, TEXT, MUTED, DIM, OK, WARN, DANGER, F, ICONS, px, label, entry,
                     Btn, Toggle, Dropdown, Slider, PianoRoll, bg_of)

MODS = (("script", "Lua scripts", "Adds a Script macro type. A script can press keys and read buttons. It can't touch files, "
         "the internet or other programs."),
        ("screen", "Screen colors", "Lets a flow check the color of a spot on the screen. Desktop apps only. It never works "
         "in games."),
        ("ai", "Describe a macro (local AI)", "Write what you want and get a draft to check. Uses Ollama on this PC. "
         "Nothing is sent online."))
SCRIPT_HELP = ("tap(key, ms)   press(key)   release(key)   wait(ms)   write(text)   play(\"macro name\")\n"
               "held(button)   app()   stick(\"lx\")   log(text)      Keys: a, space, f1, mouse_left…   Buttons: gamepad_a…")


class Phase3Pages:
    def init_phase3(self):
        self.executor.rules = {e.lower(): g["tier"] for g in self.policy["games"] for e in g["exes"]}

    def mod(self, name):
        return bool((self.store.data["settings"].get("mods") or {}).get(name))

    def set_mod(self, name, v):
        self.store.data["settings"].setdefault("mods", {})[name] = v
        self.store.save()
        if name == "script" and not v:
            for m in self.store.data["macros"]:
                if m["type"] == "script":
                    self.executor.stop_macro(m["id"])
        self.after(250, lambda: self.view == "settings" and self.refresh())

    def mode_options(self, m):
        return [(t, v) for t, v in logic.MODES if v != "script" or self.mod("script") or m["type"] == "script"]

    def cond_options(self):
        return [(t, v) for t, v in logic.CONDS if v != "pixel" or self.mod("screen")]

    # ------------------------------------------------------------------ settings
    def extras_rows(self, row, b):
        for n, (key, title, sub) in enumerate(MODS):
            r = row(b, title, sub, n == 0)
            Toggle(r, self.mod(key), lambda v, key=key: self.set_mod(key, v)).pack(side="right")
            if key == "script" and self.mod(key) and not script.available():
                label(r, "Missing from this copy", F["small"], WARN).pack(side="right", padx=px(10))

    # ------------------------------------------------------------------ script editor
    def _script_panel(self, body, m):
        box = tk.Frame(body, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        box.pack(fill="x")
        i = tk.Frame(box, bg=CARD)
        i.pack(fill="x", padx=px(16), pady=px(14))
        hd = tk.Frame(i, bg=CARD)
        hd.pack(fill="x", pady=(0, px(8)))
        label(hd, "Script", F["h2"]).pack(side="left")
        msg = label(hd, "", F["small"], DIM)
        msg.pack(side="right")
        if not self.mod("script"):
            self.tip(i, "Scripts are switched off, so this won't run. Turn them on in Settings.", WARN, bg=CARD).pack(
                fill="x", pady=(0, px(10)))
        t = tk.Text(i, bg=FIELD, fg=TEXT, insertbackground=TEXT, relief="flat", font=F["mono"], bd=0, height=18, wrap="none",
                    highlightthickness=1, highlightbackground=LINE, highlightcolor=W.ACCENT, undo=True, padx=px(10),
                    pady=px(8), tabs=px(28), selectbackground=W.ACCENT_LINE)
        t.insert("1.0", m.setdefault("script", logic.SCRIPT_START))
        t.edit_reset()
        t.pack(fill="x")
        label(i, SCRIPT_HELP, F["mono"], DIM, justify="left").pack(anchor="w", pady=(px(10), 0))
        job = [None]

        def save():
            job[0] = None
            if not t.winfo_exists():
                return
            src = t.get("1.0", "end-1c")
            if src != m.get("script"):
                m["script"] = src
                self.store.save()
            err = script.check(src) if script.available() else None
            msg.configure(text=err.replace("script:", "Line ") if err else "Looks fine", fg=DANGER if err else DIM)

        def later(e=None):
            if job[0]:
                t.after_cancel(job[0])
            job[0] = t.after(400, save)
            src = t.get("1.0", "end-1c")
            if src != m.get("script"):
                m["script"] = src        # never lost, even when the page closes before the check runs
        t.bind("<KeyRelease>", later)
        t.bind("<<Paste>>", lambda e: t.after(10, later))
        t.bind("<FocusOut>", lambda e: save())
        t.bind("<MouseWheel>", lambda e: "break" if t.yview() != (0.0, 1.0) and not t.yview_scroll(
            -1 if e.delta > 0 else 1, "units") else None)
        save()

    # ------------------------------------------------------------------ screen colors
    def pixel_fields(self, r, c, num, reload):
        num(c, "x", "x", -32768, 32767)
        num(c, "y", "y", -32768, 32767)

        def commit(v):
            v = "#" + v.strip().lstrip("#").lower()
            if len(v) == 7 and all(ch in "0123456789abcdef" for ch in v[1:]) and v != c.get("color"):
                c["color"] = v
                self.store.save()
                sw.configure(bg=v)
        entry(r, c.get("color", "#ffffff"), width=9, on_commit=commit, justify="left").pack(side="left", ipady=px(4))
        sw = tk.Frame(r, bg=c.get("color", "#ffffff"), width=px(18), height=px(18), highlightthickness=1,
                      highlightbackground=LINE_HI)
        sw.pack(side="left", padx=px(6))

        def pick():
            self.toast("Point at the spot. Reading it in 3 s", W.VIOLET)

            def grab():
                x, y = engine.cursor_pos()
                rgb = engine.pixel(x, y)
                if rgb:
                    c.update(x=x, y=y, color="#%02x%02x%02x" % rgb)
                    self.store.save()
                    reload()
            self.after(3000, grab)
        Btn(r, "Pick", None, pick, "ghost", small=True).pack(side="left", padx=(0, px(10)))
        num(c, "tol", "off by at most", 0, 255)

    # ------------------------------------------------------------------ AutoHotkey export
    def export_ahk(self, m):
        try:
            text, notes = ahk.export(m, self.store.data)
        except ValueError as ex:
            return self.toast(str(ex), WARN)
        name = "".join(c for c in m["name"] if c.isalnum() or c in " -_()").strip() or "macro"
        path = filedialog.asksaveasfilename(parent=self, title="Export to AutoHotkey", defaultextension=".ahk",
                                            initialfile=name + ".ahk", filetypes=[("AutoHotkey v2", "*.ahk")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig") as f:      # AutoHotkey wants the marker to read accents
                f.write(text)
        except OSError as ex:
            return self.toast(f"Couldn't save: {ex}", DANGER)
        self.toast(notes[0] if notes else f"Exported {os.path.basename(path)}", WARN if notes else OK)

    # ------------------------------------------------------------------ describe a macro
    def describe_macro(self):
        top, i = self._modal(620)
        bg = bg_of(i)
        label(i, "Describe a macro", F["h2"]).pack(anchor="w")
        label(i, "Say what it should do. The draft is made on this PC and nothing runs until you check it. Don't type "
                 "passwords here.", F["body"], MUTED, wraplength=px(560), justify="left").pack(anchor="w", pady=(px(6), px(10)))
        t = tk.Text(i, bg=FIELD, fg=TEXT, insertbackground=TEXT, relief="flat", font=F["body"], bd=0, height=3, wrap="word",
                    highlightthickness=1, highlightbackground=LINE, highlightcolor=W.ACCENT, padx=px(8), pady=px(6))
        t.pack(fill="x")
        t.focus_set()
        mid = tk.Frame(i, bg=bg)
        mid.pack(fill="x", pady=(px(10), 0))
        status = label(mid, "Looking for Ollama…", F["small"], DIM, wraplength=px(300), justify="left")
        status.pack(side="left")
        out = tk.Frame(i, bg=bg)
        out.pack(fill="x", pady=(px(10), 0))
        r = tk.Frame(i, bg=bg)
        r.pack(fill="x", pady=(px(16), 0))
        st = {"model": None, "busy": False, "draft": None}

        def add():
            if st["draft"]:
                name, steps = st["draft"]
                top.destroy()
                self.new_macro(steps, name)
        go = Btn(r, "Make a draft", None, lambda: make(), "primary", width=px(150))
        go.pack(side="right")
        Btn(r, "Close", None, top.destroy, "ghost").pack(side="right", padx=px(8))

        def later(fn):
            self.events.put(("call", lambda: top.winfo_exists() and fn()))

        def found(ms):
            if not ms:
                return status.configure(text="Ollama isn't running on this PC. Install it from ollama.com, get a model, "
                                             "then open this again.", fg=WARN)
            status.configure(text="")
            st["model"] = ms[0]
            Dropdown(mid, ms[0], [(x, x) for x in ms], lambda v: st.update(model=v), width=240, small=True).pack(
                side="left", before=status, padx=(0, px(12)))

        def show(draft, err):
            st["busy"] = False
            go.set(text="Make a draft")
            for w in out.winfo_children():
                w.destroy()
            status.configure(text=f"No draft: {err}" if err else "", fg=WARN)
            if draft:
                st["draft"] = draft
                label(out, draft[0], F["semi"]).pack(anchor="w", pady=(0, px(6)))
                PianoRoll(out, draft[1], {}, {}, tick=0).pack(fill="x")
                label(out, "\n".join(logic.explain({"id": "", "name": "", "type": "simple", "stage1": draft[1]}, self.store.data)
                                     .split("Plays once.")[1].strip().split("\n")[:14]), F["small"], MUTED,
                      justify="left").pack(anchor="w", pady=px(8))
                Btn(out, "Add as a new macro (off)", ICONS["add"], add, small=True).pack(anchor="w")

        def make():
            words = t.get("1.0", "end").strip()
            if st["busy"] or not st["model"] or not words:
                return
            st["busy"] = True
            go.set(text="Thinking…")

            def work():
                try:
                    d, err = ai.draft(st["model"], words, set(engine.OUTPUT_KEYS)), None
                except (OSError, ValueError) as ex:
                    d, err = None, str(ex)[:150]
                later(lambda: show(d, err))
            threading.Thread(target=work, daemon=True).start()

        def look():
            ms = ai.models()
            later(lambda: found(ms))
        threading.Thread(target=look, daemon=True).start()
        return st, t, make, add
