"""Organizing by game, shared waits, macro preview GIFs and controller buttons for practice. Mixed into App."""
import os, tkinter as tk
from tkinter import filedialog
import coach, gif, logic
import widgets as W
from widgets import (CARD, LINE, LINE_HI, MUTED, DIM, OK, WARN, F, ICONS, px, label, Btn,
                     Dropdown, VAR_ORDER)

# the usual controller layout, used until the player sets their own
PAD_DEFAULTS = {"jump": "a", "boost": "b", "move_forward": "rt", "backward": "lt", "powerslide": "x", "ball_cam": "y",
                "air_roll": "x", "air_roll_left": "lb", "air_roll_right": "rb", "air_steer_left": "ls_left",
                "air_steer_right": "ls_right", "crouch": "b", "reload": "x", "interact": "x", "sprint": "l3", "aim": "lt",
                "fire": "rt", "shoot": "rt", "attack": "x", "dodge": "b", "block": "lb"}

STARTER_GROUPS = ["Flips", "Dashes", "Flicks & Setups", "Aerial", "Legacy"]


def starter_group(m):
    i = m["id"].lower()
    if i.startswith("old"):
        return "Legacy"
    if any(x in i for x in ("musty", "breezi", "mawkzy", "zap", "kuxir")):
        return "Flicks & Setups"
    if "dash" in i:
        return "Dashes"
    if "flip" in i:
        return "Flips"
    return "Aerial" if any(x in i for x in ("stall", "reset")) else "Custom"


class HoverGif:
    """Plays a macro's GIF next to the mouse while it rests on a widget."""

    def __init__(self, widget, path):
        self.w, self.path, self.top, self.job = widget, path, None, None
        widget.bind("<Enter>", self._enter, add="+")
        for ev in ("<Leave>", "<ButtonPress>", "<Destroy>"):
            widget.bind(ev, self._leave, add="+")

    def _enter(self, e=None):
        self._leave()
        self.job = self.w.after(250, self._show)

    def _leave(self, e=None):
        if self.job:
            self.w.after_cancel(self.job)
            self.job = None
        if self.top is not None:
            self.top.destroy()
            self.top = None

    def _show(self):
        self.job = None
        t = self.top = tk.Toplevel(self.w, bg=LINE_HI)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        v = gif.GifView(t, self.path, px(320), px(200))
        v.pack(padx=1, pady=1)
        t.update_idletasks()
        x = min(self.w.winfo_rootx(), t.winfo_screenwidth() - t.winfo_reqwidth() - px(8))
        y = self.w.winfo_rooty() + self.w.winfo_height() + px(6)
        if y + t.winfo_reqheight() > t.winfo_screenheight():
            y = self.w.winfo_rooty() - t.winfo_reqheight() - px(6)
        t.geometry(f"+{x}+{y}")


class GamePages:
    # ------------------------------------------------------------------ one game at a time
    def game_menu(self):
        """The sidebar's game picker. It decides what Macros, Shared waits and Practice show."""
        ps = [(p["name"], p["id"]) for p in self.profiles()]
        if self.profile_filter not in [i for _, i in ps]:
            self.profile_filter = "all"
        sig = (self.profile_filter, tuple(ps))
        if getattr(self, "_game_sig", None) == sig:
            return
        self._game_sig = sig
        for w in self.game_slot.winfo_children():
            w.destroy()
        Dropdown(self.game_slot, self.profile_filter, [("All games & apps", "all")] + ps, self.pick_game, width=200,
                 small=True).pack(fill="x")

    def pick_game(self, pid):
        if self.rec:
            return
        self.profile_filter = pid
        if self.view in ("macros", "timing", "practice"):
            self.go(self.view)
        elif self.view == "editor":
            self.go("macros")
        elif self.view == "keys" and pid != "all":
            self._open_keys(pid)
        else:
            self.game_menu()

    def group_of(self, m):
        if "group" in m:
            return m.get("group") or ""
        if m.get("profile") == "rocket_league":       # the starter library's own groups
            return starter_group(m)
        return ""

    def set_group(self, m):
        def done(v):
            m["group"] = v.strip()[:40]
            self.store.save()
            self.toast(f"Now in {m['group']}" if m["group"] else "Taken out of its group", OK)
        names = sorted({self.group_of(x) for x in self.store.data["macros"] if x.get("profile") == m.get("profile")} - {""})
        self.prompt("Put in a group", "Group name" + (f" (you have {', '.join(names[:6])})" if names else ""), done, "Save")

    # ------------------------------------------------------------------ shared waits
    def page_timing(self):
        sc, body = self.new_scroll()
        self.header(body, "Shared waits", "A shared wait is a named pause that several macros use. Change it here once and "
                                          "every macro that uses it changes too.")
        dv, users, games = self.store.data["delay_vars"], {}, {}
        for m in self.store.data["macros"]:
            for s in logic.all_steps(m):
                if s["type"] == "delay_var":
                    users.setdefault(s["var"], []).append(m)
                    games.setdefault(s["var"], []).append(m.get("profile") or "global")
        pf, groups = self.profile_filter, {}
        for k in dv:
            gs = list(dict.fromkeys(games.get(k, [])))
            if pf != "all" and pf not in gs:
                continue
            g = pf if pf != "all" else gs[0] if len(gs) == 1 else "many" if gs else "none"
            groups.setdefault(g, []).append(k)
        titles = [(p["id"], p["name"]) for p in self.profiles()] + [("many", "Several games"), ("none", "Not used yet")]
        for gid, title in titles:
            if gid not in groups:
                continue
            label(body, title, F["caps"], MUTED).pack(anchor="w", pady=(px(10), px(8)))
            b = W.Box(body, fill=CARD, radius=16, pad=8)
            b.pack(fill="x", pady=(0, px(10)))
            hz = (self.store.profile(gid) or {}).get("grid", 0) if gid not in ("many", "none") else 0
            for n, k in enumerate(sorted(groups[gid], key=lambda k: (VAR_ORDER.index(k) if k in VAR_ORDER else 99, k))):
                if n:
                    tk.Frame(b.inner, bg=LINE, height=1).pack(fill="x", padx=px(12))
                used = sorted({m["name"] for m in users.get(k, ())})
                self._var_row(b.inner, k, dv, used, hz)
        if not groups:
            label(body, "No shared waits here yet.", F["body"], DIM).pack(anchor="w", pady=px(10))
        label(body, "Use one in a macro with the “Shared wait” step.", F["small"], DIM).pack(anchor="w", pady=(px(6), 0))
        Btn(body, "Add shared wait", ICONS["add"], self._add_var, "dashed", small=True).pack(anchor="w", pady=px(10))

    # ------------------------------------------------------------------ GIFs
    def gif_dir(self):
        return os.path.join(self._data_dir(), "gifs")

    def gif_path(self, m):
        return gif.path_of(self.gif_dir(), m.get("gif"))

    def gif_mark(self, parent, m):
        p = self.gif_path(m)
        if not p:
            return None
        l = label(parent, "GIF", F["smallsemi"], DIM)
        l.configure(highlightthickness=1, highlightbackground=LINE_HI, padx=px(4))
        HoverGif(l, p)
        return l

    def gif_panel(self, body, m):
        p = self.gif_path(m)
        if not p:
            Btn(body, "Add a GIF of what this does", ICONS["add"], lambda: self.pick_gif(m), "dashed", small=True).pack(
                anchor="w", pady=(0, px(12)))
            return
        box = tk.Frame(body, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        box.pack(fill="x", pady=(0, px(14)))
        gif.GifView(box, p, px(400), px(225)).pack(side="left", padx=px(14), pady=px(14))
        r = tk.Frame(box, bg=CARD)
        r.pack(side="left", anchor="n", pady=px(14))
        Btn(r, "Replace", None, lambda: self.pick_gif(m), small=True).pack(anchor="w")
        Btn(r, "Remove", None, lambda: (m.pop("gif", None), self.store.save(), self.refresh()), "ghost", small=True).pack(
            anchor="w", pady=px(6))

    def pick_gif(self, m):
        path = filedialog.askopenfilename(parent=self, title="Pick a GIF", filetypes=[("GIF", "*.gif")])
        if not path:
            return
        try:
            with open(path, "rb") as f:
                m["gif"] = gif.add(self.gif_dir(), f.read(gif.MAX_FILE + 1))
        except (OSError, ValueError) as ex:
            return self.toast(f"Couldn't add it: {ex}", WARN)
        self.store.save()
        self.refresh()
        if os.path.getsize(path) > gif.MAX_SHARED:
            self.toast("Added. It's over 4 MB, so it won't be included when you share this macro", WARN)

    # ------------------------------------------------------------------ practice with a controller
    def _prac_dev(self):
        d = self._prac_data().get("device")
        return d if d in ("pad", "keys") else "pad" if self.inputs.controller is not None else "keys"

    def _prac_set_dev(self, v):
        self._prac_stop(False)
        self._prac_data()["device"] = v
        self.prac["res"] = None
        self.store.save()
        self.go("practice")

    def _prac_pads(self):
        """The player's own controller buttons, kept per game (recordings keep their own)."""
        m = self.store.get(self.prac["src"])
        return self._prac_data().setdefault("pads", {}).setdefault((m or {}).get("profile") or self.prac["src"] or "-", {})

    def _prac_pad_map(self, notes, default):
        mine, actions = self._prac_pads(), {v: k for k, v in default.items()}
        out = {}
        for k in coach.lanes(notes):
            d = PAD_DEFAULTS.get(k) or PAD_DEFAULTS.get(actions.get(k, ""))
            out[k] = mine.get(k) or (k if k.startswith("gamepad_") else "gamepad_" + d if d else "")
        return out
