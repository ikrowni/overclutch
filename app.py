"""Overclutch — controller, keyboard and mouse macro studio with per-game profiles."""
import ctypes, json, os, sys, shutil, time, copy, threading, uuid, queue, math, glob, winsound

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

import tkinter as tk
import itertools, traceback, faulthandler

_cb_ids = itertools.count(1)


def _unique_register(self, func, subst=None, needcleanup=1):
    f = tk.CallWrapper(func, subst, self).__call__
    name = f"oc_cb{next(_cb_ids)}"
    self.tk.createcommand(name, f)
    if needcleanup:
        if self._tclCommands is None:
            self._tclCommands = []
        self._tclCommands.append(name)
    return name


tk.Misc._register = tk.Misc.register = _unique_register
from tkinter import filedialog
import engine
import precision
import logic
import pages2, pages3
import registry
import tray as traymod
import updater
import widgets as W
from widgets import (BG, SIDEBAR, CARD, CARD_HI, FIELD, LINE, LINE_HI, TEXT, MUTED, DIM, VIOLET, VIOLET_SOFT,
                     VIOLET_LINE, OK, WARN, DANGER, F, ICONS, px, pretty, label, entry, Box, Btn, Toggle, Slider,
                     Dropdown, Badges, HotkeyChip, ControllerView, MiniTimeline, PianoRoll, Scroll, compute_bars,
                     TICK_MS, rrect, grad_rrect, key_color, hotkey_text, pretty_var, VAR_ORDER, bg_of, mix)

APP_NAME = "Overclutch"
APP_VERSION = "3.0.1"
HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))  # bundled files when frozen
DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", HERE), APP_NAME)
OLD_DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", HERE), "GMA Rebuild")   # before the rename
DATA_FILE = os.path.join(DATA_DIR, "data.json")
BACKUP_DIR = os.path.join(DATA_DIR, "backups")
ICON_FILE = os.path.join(DATA_DIR, "icon.ico")
CRASH_LOG = os.path.join(DATA_DIR, "crash.log")


def log_error(where, text):
    """Append an error report to crash.log (kept under ~200 KB)."""
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        if os.path.exists(CRASH_LOG) and os.path.getsize(CRASH_LOG) > 200_000:
            os.replace(CRASH_LOG, CRASH_LOG + ".old")
        with open(CRASH_LOG, "a", encoding="utf-8") as f:
            f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')}  {where}  (v{APP_VERSION})\n{text}")
    except Exception:
        pass
MAX_BACKUPS = 20
RL_CATS = ["Flips", "Dashes", "Flicks & Setups", "Aerial", "Legacy"]


def rl_category(m):
    i = m["id"].lower()
    if i.startswith("old"):
        return "Legacy"
    if any(x in i for x in ("musty", "breezi", "mawkzy", "zap", "kuxir")):
        return "Flicks & Setups"
    if "dash" in i:
        return "Dashes"
    if "flip" in i:
        return "Flips"
    if any(x in i for x in ("stall", "reset")):
        return "Aerial"
    return "Custom"


def fmt_ms(ms):
    return f"{ms / 1000:.2f} s" if ms >= 1000 else f"{ms:g} ms"


def default_panic_key(d):
    """F9, or the next F-key nothing in this library uses yet."""
    s, used = d["settings"], set()
    used.add(s.get("master_toggle_key"))
    for l in logic.layers_of(s):
        used.update(l["keys"])
    used.update(s.get("record_hotkey") or [])
    for p in d["profiles"]:
        used.update((p.get("mappings") or {}).values())
    for m in d["macros"]:
        used.update(m.get("hotkey") or [])
        used.update(st.get("key") for st in logic.all_steps(m))
    return next(([k] for k in ("f9", "f10", "f11", "f7", "f6") if k not in used), [])


GRIDS = (0, 30, 60, 64, 120, 128, 144, 240)


def migrate(d):
    if "profiles" not in d:
        d["profiles"] = [
            {"id": "global", "name": "Global", "exes": [], "enabled": True, "mappings": {}},
            {"id": "rocket_league", "name": "Rocket League", "exes": ["RocketLeague.exe"], "enabled": True,
             "mappings": d.pop("mappings", {})}]
        for m in d["macros"]:
            m.setdefault("profile", "rocket_league")
    d.pop("mappings", None)
    for m in d["macros"]:
        m.setdefault("profile", "global")
    s = d.setdefault("settings", {})
    for k, v in (("close_to_tray", True), ("sound_cues", True), ("record_hotkey", ["ctrl", "shift", "r"]),
                 ("master_toggle_key", "f8"), ("stage2_window_ms", 100), ("humanize_variance_percent", 8),
                 ("stick_deadzone", 0.35), ("tray_hint_shown", False), ("modifier_key", None),
                 ("layers", []), ("double_tap_ms", 250), ("debounce_ms", 0),
                 ("hold_threshold_ms", 200), ("check_updates", True), ("rumble", True),
                 ("macro_view", "list")):
        s.setdefault(k, v)
    s["mods"] = {k: bool((s.get("mods") or {}).get(k)) for k, _, _ in pages3.MODS}
    s["layers"] = [l for l in logic.layers_of(s)]      # the old single modifier button becomes a layer
    s["modifier_key"] = None
    for p in d["profiles"]:
        p.setdefault("kind", "app" if p["id"] == "global" else "game")
        p.setdefault("grid", 120)
    if "panic_key" not in s:
        s["panic_key"] = default_panic_key(d)
    s["listening"] = True
    return d


def adopt_old_data():
    """First run after the rename: bring over the library, settings and backups from the old folder (the old
    folder is left untouched as a safety copy)."""
    old_file = os.path.join(OLD_DATA_DIR, "data.json")
    if os.path.exists(DATA_FILE) or not os.path.exists(old_file):
        return
    os.makedirs(BACKUP_DIR, exist_ok=True)
    shutil.copy2(old_file, DATA_FILE)
    old_bk = os.path.join(OLD_DATA_DIR, "backups")
    if os.path.isdir(old_bk):
        for f in os.listdir(old_bk):
            src = os.path.join(old_bk, f)
            if os.path.isfile(src) and not os.path.exists(os.path.join(BACKUP_DIR, f)):
                shutil.copy2(src, os.path.join(BACKUP_DIR, f))


class Store:
    def __init__(self):
        os.makedirs(BACKUP_DIR, exist_ok=True)
        adopt_old_data()
        if not os.path.exists(DATA_FILE):
            shutil.copy(os.path.join(HERE, "default_data.json"), DATA_FILE)
        with open(DATA_FILE, encoding="utf-8") as f:
            self.data = migrate(json.load(f))
        self.save()
        self.backup("startup")

    def get(self, mid):
        return next((m for m in self.data["macros"] if m["id"] == mid), None)

    def profile(self, pid):
        return engine.profile_of(self.data, pid)

    def save(self):
        tmp = DATA_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2)
        os.replace(tmp, DATA_FILE)

    def backup(self, reason):
        self.save()
        name = time.strftime("%Y%m%d-%H%M%S") + f"_{reason}.json"
        shutil.copy(DATA_FILE, os.path.join(BACKUP_DIR, name))
        for old in self.backups()[MAX_BACKUPS:]:
            try:
                os.remove(old)
            except OSError:
                pass

    @staticmethod
    def backups():
        return sorted(glob.glob(os.path.join(BACKUP_DIR, "*.json")), reverse=True)

    def load_from(self, path):
        with open(path, encoding="utf-8") as f:
            self.data = migrate(json.load(f))
        self.save()


TK_KEYS = {"return": "enter", "escape": "esc", "shift_l": "shift", "shift_r": "shift", "control_l": "ctrl",
           "control_r": "ctrl", "alt_l": "alt", "alt_r": "alt", "caps_lock": "capslock", "prior": "pageup",
           "next": "pagedown", "equal": "equals", "bracketleft": "lbracket", "bracketright": "rbracket",
           "apostrophe": "quote", "grave": "backtick", "win_l": "win", "win_r": "win"}


def tk_key_name(e):
    k = e.keysym.lower()
    if k.startswith("kp_") and k[3:].isdigit():
        return "num" + k[3:]
    k = TK_KEYS.get(k, k)
    return k if k in engine.KEYS else None


class App(pages3.Phase3Pages, pages2.Phase2Pages, tk.Tk):
    def __init__(self, start_hidden=False):
        super().__init__()
        W.S = self.winfo_fpixels("1i") / 96.0
        W.init_fonts()
        self.title(APP_NAME)
        self.configure(bg=BG)
        self.geometry(f"{px(1300)}x{px(860)}")
        self.minsize(px(1080), px(700))
        self.store = Store()
        self._icon()
        self.events = queue.Queue()
        self.inputs = engine.InputState()
        self.executor = engine.Executor(self.store, self.inputs, log=lambda m: self.events.put(("log", m)),
                                        on_toggle=lambda v: self.events.put(("toggled", v)),
                                        on_panic=lambda n: self.events.put(("panic", n)),
                                        on_blocked=lambda exe: self.events.put(("blocked", exe)),
                                        on_fire=self._fired)
        self.executor.sticks.start()
        self.inputs.on_press.append(lambda n: self.events.put(("press", n)))
        self.log_lines = []
        self._blocked_warned = set()
        self.lab = {"source": "live", "bench": [], "delivery": [], "busy": False, "note": ""}
        self.view = "macros"
        self.editing = None
        self.scroll = None
        self.cards = {}
        self.live_chips = []
        self.live_pads = []
        self.capture = None
        self.key_capture = None
        self.filter = "All"
        self.profile_filter = "all"
        self.keys_profile = "rocket_league" if self.store.profile("rocket_league") else "global"
        self.query = ""
        self.sel_step = {}
        self.stick_meter = None
        self.rec = None
        self.rec_pill = None
        self._rec_hk_down = False
        self._hist, self._restoring = {}, False
        _save = self.store.save
        self.store.save = lambda: (_save(), self._track_edit())
        self.init_phase2()
        self.init_phase3()
        self._build()
        for seq in ("<Control-z>", "<Control-Z>", "<Control-y>", "<Control-Y>"):
            self.bind_all(seq, self._undo_key, add="+")
        self.bind_all("<MouseWheel>", lambda e: self.scroll and self.scroll.wheel(e))
        self.bind_all("<KeyPress>", self._keypress, add="+")
        self.bind_all("<ButtonPress>", self._mousepress, add="+")
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.tray = traymod.Tray(ICON_FILE, APP_NAME, lambda c: self.events.put(("tray", c)),
                                 self._tray_menu)
        self.after(50, self._dark_titlebar)
        self.after(33, self._live)
        self.log("Ready")
        self.update_info = None
        if "--updated" in sys.argv:
            self.after(800, lambda: self.toast(f"Updated to {APP_NAME} {APP_VERSION}", OK))
        if self.store.data["settings"].get("check_updates", True):
            self.after(3000, self.check_for_updates)
        self.after(10000, updater.cleanup_old)
        if start_hidden:
            self.withdraw()

    # ------------------------------------------------------------------ window chrome
    def _icon(self):
        def col(x, y, n=32):
            inside = (min(x, n - 1 - x) + min(y, n - 1 - y) > 3) or (3 < x < n - 4) or (3 < y < n - 4)
            if not inside:
                return None
            bolt = [(17, 5), (9, 17), (15, 17), (13, 27), (23, 13), (17, 13), (19, 5)]
            if self._in_poly(x + .5, y + .5, bolt):
                return "#151515"
            return W.ACCENT
        img = tk.PhotoImage(width=32, height=32)
        for y in range(32):
            img.put("{" + " ".join(col(x, y) or "#0b0b10" for x in range(32)) + "}", to=(0, y))
        self.iconphoto(True, img)
        self._iconimg = img
        try:
            traymod.write_icon(ICON_FILE, col)
            self.iconbitmap(ICON_FILE)
        except Exception:
            pass

    @staticmethod
    def _in_poly(x, y, pts):
        inside = False
        j = len(pts) - 1
        for i in range(len(pts)):
            xi, yi = pts[i]
            xj, yj = pts[j]
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                inside = not inside
            j = i
        return inside

    def _dark_titlebar(self):
        try:
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            v = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(v), 4)
            col = ctypes.c_int(0x00100F0F)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(col), 4)
        except Exception:
            pass

    # ------------------------------------------------------------------ layout
    @staticmethod
    def _here():
        return HERE

    @staticmethod
    def _data_dir():
        return DATA_DIR

    def show_nav(self):
        """Put the sidebar entries in order, leaving out the ones switched off in Settings."""
        s = self.store.data["settings"]
        for n in self.nav.values():
            n.pack_forget()
        for k, n in self.nav.items():
            if k not in ("practice", "desktop") or s.get("show_" + k, True):
                n.pack(fill="x", pady=1)

    def _build(self):
        self.side = tk.Frame(self, bg=SIDEBAR, width=px(264))
        self.side.pack(side="left", fill="y")
        self.side.pack_propagate(False)
        tk.Frame(self, bg=LINE, width=1).pack(side="left", fill="y")
        self.main = tk.Frame(self, bg=BG)
        self.main.pack(side="left", fill="both", expand=True)

        s = tk.Frame(self.side, bg=SIDEBAR)
        s.pack(fill="both", expand=True, padx=px(16), pady=(px(22), px(16)))
        brand = tk.Frame(s, bg=SIDEBAR)
        brand.pack(fill="x", padx=px(8), pady=(px(2), px(22)))
        mark = tk.Canvas(brand, width=px(10), height=px(10), bg=SIDEBAR, highlightthickness=0)
        mark.create_rectangle(0, 0, px(10), px(10), fill=W.ACCENT, outline="")
        mark.pack(side="left", pady=(px(2), 0))
        label(brand, APP_NAME, ("Segoe UI Variable Display Semib", 14)).pack(side="left", padx=px(10))
        label(brand, APP_VERSION, F["small"], DIM).pack(side="left", pady=(px(4), 0))

        self.nav = {}
        for key, text, icon in (("macros", "Macros", "macros"), ("profiles", "Games & Apps", "game"),
                                ("timing", "Timing", "timing"), ("practice", "Practice", "play"),
                                ("desktop", "Desktop", "layers"), ("settings", "Settings", "settings")):
            n = NavItem(s, text, ICONS[icon], lambda k=key: self.go(k))
            self.nav[key] = n
        self.show_nav()

        foot = tk.Frame(s, bg=SIDEBAR)
        foot.pack(side="bottom", fill="x")
        self.update_slot = tk.Frame(foot, bg=SIDEBAR)    # "update available" card appears here
        self.update_slot.pack(fill="x")
        st = Box(foot, fill=CARD, radius=6, pad=14)
        st.pack(fill="x")
        r1 = tk.Frame(st.inner, bg=CARD)
        r1.pack(fill="x")
        self.pad_dot = tk.Canvas(r1, width=px(10), height=px(10), bg=CARD, highlightthickness=0)
        self.pad_oval = self.pad_dot.create_oval(1, 1, px(9), px(9), fill=DIM, outline="")
        self.pad_dot.pack(side="left")
        self.pad_text = label(r1, "Looking for controller…", F["smallsemi"], MUTED)
        self.pad_text.pack(side="left", padx=px(8))
        self.press_text = label(r1, "", F["smallsemi"], CARD)     # flashes the last button you pressed
        self.press_text.pack(side="right")
        self._press_t, self._prev_held = 0.0, set()
        r2 = tk.Frame(st.inner, bg=CARD)
        r2.pack(fill="x", pady=(px(6), 0))
        label(r2, ICONS["game"], F["iconsm"], DIM).pack(side="left", padx=(px(1), 0))
        self.prof_text = label(r2, "", F["small"], MUTED, anchor="w")
        self.prof_text.pack(side="left", padx=px(8), fill="x", expand=True)
        self.block_text = label(st.inner, "", F["small"], WARN, anchor="w", justify="left", wraplength=px(196))
        tk.Frame(st.inner, bg=LINE, height=1).pack(fill="x", pady=px(12))
        mr = tk.Frame(st.inner, bg=CARD)
        mr.pack(fill="x")
        mt = tk.Frame(mr, bg=CARD)
        mt.pack(side="left", fill="x", expand=True)
        self.master_title = label(mt, "Macros active", F["semi"])
        self.master_title.pack(anchor="w")
        self.master_sub = label(mt, "", F["small"], DIM)
        self.master_sub.pack(anchor="w")
        self.master_tg = Toggle(mr, self.executor.enabled, lambda v: self.executor.set_enabled(v))
        self.master_tg.pack(side="right")
        self.go("macros")

    def go(self, view, **kw):
        if self.rec:
            return
        if view != "practice":
            self._prac_stop(False)
        self.store.save()
        self.view = view
        for k, n in self.nav.items():
            n.set_active(k == view or (view == "editor" and k == "macros") or (view == "keys" and k == "profiles")
                         or (view == "lab" and k == "timing"))
        for w in self.main.winfo_children():
            w.destroy()
        self.cards, self.live_chips, self.stick_meter, self.scroll = {}, [], None, None
        self.live_pads = []
        self.log_box = None
        self.lab_ui = self.prac_ui = self.clip_ui = None
        if view != "editor":
            self.editing = None
        getattr(self, "page_" + view)(**kw)

    def refresh(self):
        kw = {"mid": self.editing["id"], "scroll_to": self.scroll.yview() if self.scroll else 0} \
            if self.view == "editor" and self.editing else {}
        self.go(self.view, **kw)

    def new_scroll(self):
        sc = Scroll(self.main)
        sc.pack(fill="both", expand=True)
        self.scroll = sc
        body = tk.Frame(sc.inner, bg=BG)
        body.pack(fill="both", expand=True, padx=px(38), pady=(px(30), px(48)))
        return sc, body

    def header(self, parent, title, sub):
        head = tk.Frame(parent, bg=BG)
        head.pack(fill="x", pady=(0, px(18)))
        left = tk.Frame(head, bg=BG)
        left.pack(side="left")
        label(left, title, F["title"]).pack(anchor="w")
        self.sub_label = label(left, sub, F["small"], DIM)
        self.sub_label.pack(anchor="w", pady=(px(2), 0))
        return head

    def profiles(self):
        return self.store.data["profiles"]

    def pname(self, pid):
        p = self.store.profile(pid)
        return p["name"] if p else "Global"

    def tip(self, parent, text, color=WARN, action=None, action_text=None, bg=BG):
        bgc = CARD
        line = {WARN: "#5a4c1f", DANGER: "#5c2a2a", OK: "#24503a", VIOLET: VIOLET_LINE}.get(color, LINE)
        box = tk.Frame(parent, bg=bgc, highlightthickness=1, highlightbackground=line)
        inner = tk.Frame(box, bg=bgc)
        inner.pack(fill="x", padx=px(14), pady=px(10))
        label(inner, ICONS["warn"] if color in (WARN, DANGER) else ICONS["info"], F["iconsm"], color).pack(side="left")
        label(inner, text, F["body"], {WARN: "#fde68a", DANGER: "#fecdd3"}.get(color, TEXT), anchor="w",
              justify="left", wraplength=px(700)).pack(side="left", padx=px(10), fill="x", expand=True)
        if action:
            Btn(inner, action_text, None, action, small=True).pack(side="right")
        return box

    # ------------------------------------------------------------------ macros page
    def page_macros(self):
        sc, body = self.new_scroll()
        head = self.header(body, "Macros", "")
        Btn(head, "New macro", ICONS["add"], self.new_macro, "primary").pack(side="right", anchor="s")
        add = Btn(head, "Add  \u25be", None, None, "secondary")
        add.command = lambda: W.popup_menu(add, [("Record a macro", lambda: self.start_recording()),
                                                 ("Import a file…", self.import_macros),
                                                 ("Browse packs…", self.browse_packs)] + (
            [("Describe a macro…", self.describe_macro)] if self.mod("ai") else []), align_right=True)
        add.pack(side="right", anchor="s", padx=(px(8), 0))
        sb = tk.Frame(head, bg=FIELD, highlightthickness=1, highlightbackground=LINE, highlightcolor=VIOLET)
        sb.pack(side="right", anchor="s", padx=px(10), ipady=px(6))
        label(sb, ICONS["search"], F["iconsm"], DIM).pack(side="left", padx=(px(12), px(6)))
        se = tk.Entry(sb, bg=FIELD, fg=TEXT, insertbackground=TEXT, relief="flat", font=F["body"], width=20, bd=0)
        se.insert(0, self.query)
        se.pack(side="left", padx=(0, px(12)))
        se.bind("<KeyRelease>", lambda e: self._search(se.get()))
        self._update_sub()

        fr = tk.Frame(body, bg=BG)
        fr.pack(fill="x", pady=(0, px(4)))
        Dropdown(fr, self.profile_filter, [("All games & apps", "all")] + [(p["name"], p["id"]) for p in self.profiles()],
                 self._pfilter, width=170, small=True).pack(side="left", padx=(0, px(10)))
        self.chip_btns = {}
        for f in ("All", "Enabled", "2-Stage", "Repeat"):
            b = Btn(fr, f, variant="chip", small=True, active=self.filter == f, command=lambda f=f: self._filter(f))
            b.pack(side="left", padx=(0, px(6)))
            self.chip_btns[f] = b
        mode = self.store.data["settings"].get("macro_view", "list")
        for val, icon, tip in (("cards", W.GRID_VIEW, "Cards"), ("list", W.LIST_VIEW, "List")):
            vb = Btn(fr, "", icon, lambda val=val: self._set_view(val), "ghost", small=True, active=mode == val)
            vb.pack(side="right")
            W.Tooltip(vb, tip + " view")
        conf = engine.hotkey_conflicts(self.store.data)
        if conf:
            self.tip(body, f"{len(conf)} enabled macros share a hotkey with another macro in the same game. Only one "
                           f"should be enabled per button — look for \u201cHotkey clash\u201d.", DANGER).pack(
                fill="x", pady=(px(10), 0))
        self.grid_area = tk.Frame(body, bg=BG)
        self.grid_area.pack(fill="both", expand=True)
        self.grid_area.bind("<Configure>", lambda e: self._reflow(e.width))
        self.render_cards()

    def _set_view(self, mode):
        self.store.data["settings"]["macro_view"] = mode
        self.store.save()
        self.go("macros")

    def _update_sub(self):
        ms = self.store.data["macros"]
        en = sum(1 for m in ms if m.get("enabled"))
        self.sub_label.configure(text=f"{en} active  ·  {len(ms)} macros  ·  {len(self.profiles())} games & apps")

    def _search(self, q):
        self.query = q
        self.render_cards()

    def _filter(self, f):
        self.filter = f
        for k, b in self.chip_btns.items():
            b.set(active=k == f)
        self.render_cards()

    def _pfilter(self, pid):
        self.profile_filter = pid
        self.render_cards()

    def _visible(self, m):
        q = self.query.strip().lower()
        if q and q not in m["name"].lower() and q not in m["id"].lower():
            return False
        if self.profile_filter != "all" and m.get("profile") != self.profile_filter:
            return False
        f = self.filter
        if f == "Enabled":
            return bool(m.get("enabled"))
        if f == "2-Stage":
            return m["type"] == "staged"
        if f == "Repeat":
            return bool(m.get("stage1_repeat_while_held") or m.get("stage2_repeat_while_held") or
                        logic.mode_of(m) == "toggle")
        return True

    def _group(self, m):
        if m.get("profile") == "rocket_league":
            c = rl_category(m)
            return ("Rocket League · " + c) if self.profile_filter == "all" else c
        return self.pname(m.get("profile"))

    def render_cards(self):
        for w in self.grid_area.winfo_children():
            w.destroy()
        self.cards, self.live_chips = {}, []
        self.card_groups = []
        self._last_flow = None
        self.conflicts = engine.hotkey_conflicts(self.store.data)
        groups = {}
        for m in self.store.data["macros"]:
            if self._visible(m):
                groups.setdefault(self._group(m), []).append(m)
        if not groups:
            e = tk.Frame(self.grid_area, bg=BG)
            e.pack(pady=px(70))
            label(e, ICONS["macros"], ("Segoe Fluent Icons", 28), "#43464d").pack()
            label(e, "No macros here yet", F["h2"]).pack(pady=(px(10), px(2)))
            label(e, "Create one, record one, or import a .ocmacro file.", F["body"], DIM).pack()
            return
        order = []
        for p in self.profiles():
            if p["id"] == "rocket_league":
                order += [("Rocket League · " + c) if self.profile_filter == "all" else c for c in RL_CATS + ["Custom"]]
            else:
                order.append(p["name"])
        order += [g for g in groups if g not in order]
        for cat in order:
            if cat not in groups:
                continue
            sec = tk.Frame(self.grid_area, bg=BG)
            sec.pack(fill="x", pady=(px(18), px(8)))
            label(sec, cat, F["caps"], MUTED).pack(side="left")
            label(sec, f"  {len(groups[cat])}", F["caps"], "#4d5058").pack(side="left")
            tk.Frame(sec, bg=LINE, height=1).pack(side="left", fill="x", expand=True, padx=(px(12), 0))
            if self.store.data["settings"].get("macro_view", "list") == "list":
                box = tk.Frame(self.grid_area, bg=CARD, highlightthickness=1, highlightbackground=LINE)
                box.pack(fill="x")
                for n, m in enumerate(groups[cat]):
                    if n:
                        tk.Frame(box, bg=LINE, height=1).pack(fill="x")
                    self.make_row(box, m)
                continue
            g = tk.Frame(self.grid_area, bg=BG)
            g.pack(fill="x")
            cards = [self.make_card(g, m) for m in groups[cat]]
            self.card_groups.append((g, cards))
        self._reflow(self.grid_area.winfo_width())

    def _reflow(self, width):
        if width <= 1 or not getattr(self, "card_groups", None):
            return
        gap, minw = px(14), px(290)
        cols = max(1, (width + gap) // (minw + gap))
        cw = int((width - gap * (cols - 1)) / cols)
        if self._last_flow == (cols, cw):
            return
        self._last_flow = (cols, cw)
        for g, cards in self.card_groups:
            for c in range(cols):
                g.grid_columnconfigure(c, minsize=cw, weight=0)
            for i, b in enumerate(cards):
                b.configure(width=cw)
                b.grid(row=i // cols, column=i % cols, padx=(0 if i % cols == 0 else gap, 0), pady=(0, gap),
                       sticky="nw")

    def _badges(self, m, with_profile=False):
        out = []
        if m["id"] in getattr(self, "conflicts", {}):
            out.append(("Hotkey clash", "rose"))
        if with_profile:
            out.append((self.pname(m.get("profile")), "gray"))
        lay = logic.layer_by_id(self.store.data["settings"], m.get("layer"))
        if (m.get("layer") or "base") != "base":
            out.append((lay["name"] if lay else "No layer", "teal" if lay else "rose"))
        if logic.trigger_of(m) != "press":
            out.append((next(n for n, v in logic.TRIGGERS if v == logic.trigger_of(m)), "blue"))
        mode = logic.mode_of(m)
        if mode in ("toggle", "latch", "sequence"):
            out.append(({"toggle": "On / off", "latch": "Hold lock", "sequence": "Sequence"}[mode], "violet"))
        if m["type"] == "staged":
            out.append(("2-Stage", "violet"))
        if m["type"] in ("flow", "script"):
            out.append((logic.SHORT_MODES[m["type"]], "violet"))
        if m["type"] == "conditional":
            out.append(("Stick L / R", "teal"))
        if m.get("stage1_repeat_while_held") or m.get("stage2_repeat_while_held"):
            out.append(("Repeat", "blue"))
        if m.get("humanize"):
            out.append(("Humanized", "amber"))
        return out

    def _macro_stats(self, m):
        dv = self.store.data["delay_vars"]
        n, total = 0, 0
        for sk, _ in logic.lanes_of(m):
            st = m.get(sk) or []
            n += len(st)
            total += compute_bars(st, dv)[2]
        return n, total

    @staticmethod
    def _no_steps(m):
        return {"conditional": "Conditional · picks left/right by stick", "flow": "Flow · plays blocks",
                "script": "Script · Lua"}.get(m["type"], "No steps yet")

    def make_card(self, parent, m):
        b = Box(parent, fill=CARD, outline=LINE, radius=16, pad=16, width=px(290))
        i = b.inner
        top = tk.Frame(i, bg=CARD)
        top.pack(fill="x")
        label(top, m["name"], F["h3"], TEXT if m.get("enabled") else MUTED, anchor="w").pack(side="left", fill="x",
                                                                                           expand=True)
        tg = Toggle(top, m.get("enabled"), lambda v, m=m: self.set_enabled(m, v, rerender=True))
        tg.pack(side="right")
        bd = self._badges(m, with_profile=self.profile_filter == "all" and m.get("profile") != "rocket_league")
        if bd:
            Badges(i, bd).pack(anchor="w", pady=(px(8), 0))
        steps = logic.all_steps(m)
        MiniTimeline(i, steps, self.store.data["delay_vars"], width=10, height=40, empty=self._no_steps(m)).pack(fill="x", pady=px(12))
        foot = tk.Frame(i, bg=CARD)
        foot.pack(fill="x")
        chip = HotkeyChip(foot, self._shown_hotkey(m), "No hotkey assigned")
        chip.pack(side="left")
        self.live_chips.append(chip)
        if m["type"] not in ("conditional", "flow", "script"):
            n, total = self._macro_stats(m)
            label(foot, f"{n} steps  ·  {fmt_ms(total)}", F["small"], DIM).pack(side="right")
        self.cards[m["id"]] = {"box": b, "hover": False}

        def open_(e, mid=m["id"]):
            self.go("editor", mid=mid)

        def bind_rec(w):
            if w is tg:
                return
            w.bind("<Button-1>", open_)
            w.bind("<Enter>", lambda e, mid=m["id"]: self._hover(mid), add="+")
            w.bind("<Leave>", lambda e, mid=m["id"]: self._hover(mid), add="+")
            w.configure(cursor="hand2")
            for c in w.winfo_children():
                bind_rec(c)
        bind_rec(b)
        return b

    def make_row(self, parent, m):
        """One line per macro: name, what it is, hotkey, length and the on/off switch."""
        row = tk.Frame(parent, bg=CARD, cursor="hand2")
        row.pack(fill="x")
        bar = tk.Frame(row, bg=CARD, width=px(3))
        bar.pack(side="left", fill="y")
        inner = tk.Frame(row, bg=CARD)
        inner.pack(side="left", fill="x", expand=True, padx=(px(12), px(14)), pady=px(9))
        tg = Toggle(inner, m.get("enabled"), lambda v, m=m: self.set_enabled(m, v, rerender=True))
        tg.pack(side="right")
        stat = None
        if m["type"] not in ("conditional", "flow", "script"):
            n, total = self._macro_stats(m)
            stat = label(inner, fmt_ms(total), F["mono"], DIM, width=8, anchor="e")
            stat.pack(side="right", padx=(0, px(18)))
        chip = HotkeyChip(inner, self._shown_hotkey(m), "No hotkey")
        chip.pack(side="right", padx=(0, px(18)))
        self.live_chips.append(chip)
        name = label(inner, m["name"], F["semi"], TEXT if m.get("enabled") else MUTED, anchor="w")
        name.pack(side="left")
        bd = self._badges(m, with_profile=self.profile_filter == "all" and m.get("profile") != "rocket_league")
        widgets = [row, bar, inner, name, chip, tg] + ([stat] if stat else [])
        if bd:
            b = Badges(inner, bd)
            b.pack(side="left", padx=(px(12), 0))
            widgets.append(b)
        self.cards[m["id"]] = {"box": row, "bar": bar, "kind": "row", "hover": False, "t": 0.0, "bg": widgets[2:],
                               "rowbg": [row, inner, name, chip, tg] + widgets[6:]}

        def open_(e, mid=m["id"]):
            self.go("editor", mid=mid)

        def bind_rec(w):
            if w is tg:
                return
            w.bind("<Button-1>", open_)
            w.bind("<Enter>", lambda e, mid=m["id"]: self._hover(mid), add="+")
            w.bind("<Leave>", lambda e, mid=m["id"]: self._hover(mid), add="+")
            for c in w.winfo_children():
                bind_rec(c)
        bind_rec(row)
        tg.bind("<Enter>", lambda e, mid=m["id"]: self._hover(mid), add="+")
        return row

    def _animate_row(self, c, running):
        """Hover fades the row in over a few frames; a running macro gets a pulsing accent edge."""
        target = 1.0 if c["hover"] else 0.0
        if c["t"] != target:
            c["t"] = min(1.0, c["t"] + 0.34) if target > c["t"] else max(0.0, c["t"] - 0.34)
            col = mix(CARD, "#1f2125", c["t"])
            for w in c["rowbg"]:
                try:
                    w.configure(bg=col)
                    if isinstance(w, (HotkeyChip, Badges)):
                        w.draw() if hasattr(w, "draw") else None
                except tk.TclError:
                    pass
        edge = W.grad_at((math.sin(time.time() * 5) + 1) / 2) if running else mix(CARD, "#1f2125", c["t"])
        if c["bar"].cget("bg") != edge:
            c["bar"].configure(bg=edge)

    def _hover(self, mid):
        self.after(1, lambda: self._hover_check(mid))

    def _hover_check(self, mid):
        c = self.cards.get(mid)
        if not c:
            return
        try:
            w = self.winfo_containing(*self.winfo_pointerxy())
        except Exception:
            w = None
        inside = False
        while w is not None:
            if w is c["box"]:
                inside = True
                break
            w = w.master
        c["hover"] = inside

    def set_enabled(self, m, v, rerender=False):
        m["enabled"] = v
        if not v:
            self.executor.stop_macro(m["id"])
        self.store.save()
        self.toast(f"{m['name']} {'enabled' if v else 'disabled'}", OK if v else DIM)
        if self.view == "macros":
            self._update_sub()
            if rerender:
                y = self.scroll.yview() if self.scroll else 0
                self.after(260, lambda: (self.render_cards(), self.scroll and self.scroll.restore(y)))

    def new_macro(self, steps=None, name="New Macro"):
        pid = self.profile_filter if self.profile_filter != "all" else "global"
        m = {"id": f"custom_{uuid.uuid4().hex[:8]}", "name": name, "type": "simple", "enabled": False,
             "hotkey": [], "humanize": False, "stage1": steps or [], "stage1_repeat_while_held": False,
             "profile": pid}
        self.store.data["macros"].append(m)
        self.store.save()
        self.go("editor", mid=m["id"])
        return m

    # ------------------------------------------------------------------ editor page
    def page_editor(self, mid, scroll_to=0.0):
        m = self.store.get(mid)
        if not m:
            return self.go("macros")
        self.editing = m
        snap = json.dumps(m, sort_keys=True)
        h = self._hist.get(m["id"])
        if not h or h["cur"] != snap:          # changed elsewhere since: start a fresh history
            self._hist[m["id"]] = {"undo": [], "redo": [], "cur": snap}
        self.conflicts = engine.hotkey_conflicts(self.store.data)
        sc, body = self.new_scroll()
        sc.restore(scroll_to)
        bar = tk.Frame(body, bg=BG)
        bar.pack(fill="x", pady=(0, px(14)))
        Btn(bar, "Macros", ICONS["back"], lambda: self.go("macros"), "ghost", small=True).pack(side="left")
        hist = self._hist[m["id"]]
        ub =Btn(bar, "", "\uE7A7", lambda: self.undo(), "ghost", small=True)
        ub.pack(side="left", padx=(px(10), 0))
        W.Tooltip(ub, "Undo  (Ctrl+Z)" + ("" if hist["undo"] else " — nothing yet"))
        rb = Btn(bar, "", "\uE7A6", lambda: self.undo(redo=True), "ghost", small=True)
        rb.pack(side="left")
        W.Tooltip(rb, "Redo  (Ctrl+Y)")
        more = Btn(bar, "", W.MORE, None, "ghost")
        more.command = lambda: W.popup_menu(more, [
            ("Timing tools…", lambda: self.timing_tools(m)), ("Check timing", lambda: self.check_timing(m)),
            ("Explain in words…", lambda: self.explain_macro(m)), (None, None), ("Export…", lambda: self.export_macro(m)),
            ("Export to AutoHotkey…", lambda: self.export_ahk(m)),
            ("Duplicate", lambda: self.duplicate(m)), (None, None), ("!Delete macro", lambda: self.delete_macro(m))],
            align_right=True)
        more.pack(side="right")
        W.Tooltip(more, "More: timing tools, explain, export, duplicate, delete")
        if m["type"] not in ("conditional", "flow", "script"):
            Btn(bar, "Record steps", "", lambda: self.start_recording(m)).pack(side="right", padx=(px(8), 0))
        self.test_btn = Btn(bar, "Test in 3s", ICONS["play"], lambda: self.test(m), "primary", width=px(130))
        self.test_btn.pack(side="right", padx=(px(8), 0))

        ne = tk.Entry(body, bg=BG, fg=TEXT, insertbackground=TEXT, relief="flat", font=F["title"], bd=0,
                      highlightthickness=0, selectbackground=VIOLET)
        ne.insert(0, m["name"])
        ne.pack(fill="x")

        def rename(e=None):
            v = ne.get().strip()
            if v and v != m["name"]:
                m["name"] = v
                self.store.save()
        ne.bind("<FocusOut>", rename)
        ne.bind("<Return>", lambda e: (rename(), self.focus_set()))
        meta = tk.Frame(body, bg=BG)
        meta.pack(fill="x", pady=(px(6), px(20)))
        n, total = self._macro_stats(m)
        bd = self._badges(m)
        if bd:
            Badges(meta, bd).pack(side="left", padx=(0, px(10)))
        if m["type"] not in ("conditional", "flow", "script"):
            label(meta, f"{n} steps  ·  {fmt_ms(total)} total", F["body"], DIM).pack(side="left")

        panel = tk.Frame(body, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        panel.pack(fill="x", pady=(0, px(14)))
        weights = {0: 2, 1: 2, 2: 4, 3: 2, 4: 2}
        for col, wt in weights.items():
            panel.grid_columnconfigure(col * 2, weight=wt, uniform="p")
            if col:
                tk.Frame(panel, bg=LINE, width=1).grid(row=0, column=col * 2 - 1, sticky="ns")

        def prop(col, title):
            cell = tk.Frame(panel, bg=CARD)
            cell.grid(row=0, column=col * 2, sticky="nsew", padx=px(14), pady=px(12))
            label(cell, title, F["caps"], MUTED).pack(anchor="w", pady=(0, px(8)))
            row = tk.Frame(cell, bg=CARD)
            row.pack(fill="x")
            return row

        r = prop(0, "Status")
        st = label(r, "Enabled" if m.get("enabled") else "Disabled", F["semi"])
        st.pack(side="left")
        Toggle(r, m.get("enabled"), lambda v: (self.set_enabled(m, v),
                                               st.configure(text="Enabled" if v else "Disabled"))).pack(side="right")
        r = prop(1, "Game / app")
        Dropdown(r, m.get("profile", "global"), [(p["name"], p["id"]) for p in self.profiles()],
                 lambda v: self._set(m, "profile", v, reload=True), width=150, small=True).pack(side="left", fill="x")
        r = prop(2, "Hotkey")
        chip = HotkeyChip(r, m.get("hotkey"), "None")
        chip.pack(side="left")
        self.live_chips.append(chip)
        Btn(r, "", ICONS["close"], lambda: self._set_hotkey(m, []), "ghost", small=True).pack(side="right")
        Btn(r, "Assign", None, lambda: self.capture_hotkey(m), small=True).pack(side="right")
        lr = tk.Frame(r.master, bg=CARD)
        lr.pack(fill="x", pady=(px(10), 0))
        st_ = self.store.data["settings"]
        layers = logic.layers_of(st_)
        cur = m.get("layer") or "base"
        opts = [("Normal layer", "base")] + [(l["name"], l["id"]) for l in layers] + [("New layer…", "+")]
        if logic.layer_of(m, st_) == "off":
            opts.insert(1, ("Missing layer", cur))
        Dropdown(lr, cur, opts, lambda v: self._set_layer(m, v), width=100, small=True).pack(
            side="left", fill="x", expand=True)
        trig = logic.trigger_of(m)
        Dropdown(lr, trig, list(logic.TRIGGERS), lambda v: self._set(m, "trigger", v, reload=True), width=100,
                 small=True).pack(side="left", padx=(px(6), 0), fill="x", expand=True)
        hold, dbl = st_.get("hold_threshold_ms", 200), st_.get("double_tap_ms", 250)
        help_ = {"tap": f"Runs when you let go within {hold} ms.", "hold": f"Runs after you hold it for {hold} ms.",
                 "double": f"Runs on a second press within {dbl} ms. An \u201con tap\u201d macro on the same button "
                           "then waits that long before it runs.",
                 "release": "Runs when you let go of the button.",
                 "both": "Runs on the press and again on the release, like a switch that clicks both ways."}.get(trig)
        if help_:
            ic = label(lr, W.INFO, F["iconsm"], DIM, cursor="question_arrow")
            ic.pack(side="left", padx=(px(8), 0))
            W.Tooltip(ic, help_ + " Times are in Settings.")
        if logic.layer_of(m, st_) == "off":
            label(r.master, "Its layer doesn't exist, so it never runs", F["small"], WARN).pack(anchor="w",
                                                                                               pady=(px(6), 0))
        r = prop(3, "Type")
        if m["type"] == "conditional":
            label(r, "Stick left / right", F["semi"]).pack(side="left")
        else:
            Dropdown(r, logic.mode_of(m), self.mode_options(m), lambda v: self._set_mode(m, v), width=120,
                     small=True, label_fn=logic.SHORT_MODES.get).pack(side="left", fill="x", expand=True)
        r = prop(4, "Humanize timing")
        var = self.store.data["settings"].get("humanize_variance_percent", 8)
        label(r, f"±{var}%", F["semi"], TEXT if m.get("humanize") else MUTED).pack(side="left")
        Toggle(r, m.get("humanize"), lambda v: self._set(m, "humanize", v)).pack(side="right")

        if m["id"] in self.conflicts:
            self.tip(body, "Hotkey clash: " + ", ".join(self.conflicts[m["id"]]) + " uses the same hotkey in this "
                     "game. Both would fire together.", DANGER).pack(fill="x", pady=(0, px(14)))
        p = self.store.profile(m.get("profile"))
        if p and logic.scope_rank(p):
            label(body, "Only runs while " + self._where(p) + " is in front.", F["small"], DIM).pack(
                anchor="w", pady=(0, px(12)))
        if m["type"] == "conditional":
            self._conditional_panel(body, m)
            return
        self.stage_boxes = {}
        if m["type"] == "flow":
            self._flow_panel(body, m)
            return
        if m["type"] == "script":
            self._script_panel(body, m)
            return
        self.stage_area = tk.Frame(body, bg=BG)
        self.stage_area.pack(fill="x")
        self.stage_boxes = {}
        for sk, _ in logic.lanes_of(m):
            holder = tk.Frame(self.stage_area, bg=BG)
            holder.pack(fill="x", pady=(0, px(14)))
            self.stage_boxes[sk] = holder
            self.build_stage(m, sk)

    def _track_edit(self):
        m = self.editing
        if self._restoring or self.view != "editor" or not m:
            return
        h = self._hist.get(m["id"])
        snap = json.dumps(m, sort_keys=True)
        if h and snap != h["cur"]:
            h["undo"].append(h["cur"])
            del h["undo"][:-100]
            h["cur"] = snap
            h["redo"].clear()

    def undo(self, redo=False):
        m = self.editing
        h = self._hist.get(m["id"]) if (m and self.view == "editor") else None
        if not h:
            return
        src, dst = (h["redo"], h["undo"]) if redo else (h["undo"], h["redo"])
        if not src:
            return self.toast("Nothing to redo" if redo else "Nothing to undo", MUTED)
        dst.append(h["cur"])
        h["cur"] = src.pop()
        m.clear()
        m.update(json.loads(h["cur"]))
        self._restoring = True
        try:
            self.store.save()
        finally:
            self._restoring = False
        self.refresh()
        self.toast("Redone" if redo else "Undone", OK)

    def _undo_key(self, e):
        if self.view != "editor" or isinstance(self.focus_get(), (tk.Entry, tk.Text)) or self.capture or self.key_capture:
            return
        self.undo(redo=e.keysym.lower() == "y" or bool(e.state & 0x1))
        return "break"

    def _set(self, m, k, v, reload=False):
        m[k] = v
        self.store.save()
        if reload:
            self.refresh()

    def _set_mode(self, m, mode):
        self.executor.stop_macro(m["id"])
        logic.set_mode(m, mode)
        self.store.save()
        self.refresh()

    def tick_ms(self, m):
        """One game tick in this macro's game or app, in ms (0 = it has no tick grid)."""
        hz = (self.store.profile(m.get("profile")) or {}).get("grid", 120)
        return 1000 / hz if hz else 0

    @staticmethod
    def _where(p):
        parts = [", ".join(p.get("exes") or []) or None,
                 "a window titled " + " or ".join(p["titles"]) if p.get("titles") else None,
                 "a " + " or ".join(p["classes"]) + " window" if p.get("classes") else None]
        return " with ".join(x for x in parts if x)

    def _set_hotkey(self, m, hk):
        self._set(m, "hotkey", hk, reload=True)

    def _shown_hotkey(self, m):
        """Hotkey as the user has to press it: alternate macros show the modifier first (Back + D-Pad Left)."""
        return engine.full_hotkey(m, self.store.data["settings"])

    def _set_layer(self, m, val):
        if val == "+":
            self.refresh()
            return self.new_layer(then=lambda l: self._set(m, "layer", l["id"], reload=True))
        self._set(m, "layer", val, reload=True)

    def new_layer(self, then=None, name=None, mode="hold"):
        def save(hk):
            l = {"id": f"l_{uuid.uuid4().hex[:6]}", "name": name or f"Layer {len(self._layers()) + 1}", "keys": hk,
                 "mode": mode, "pass": False}
            if not self._layer_keys_ok(hk, None):
                return
            self._layers().append(l)
            self._free_keys(hk)
            self.store.save()
            then(l) if then else self.refresh()
        self.capture_combo("New layer", "Press the button that switches to this layer, or hold two together. Pick "
                           "something you don't use in game, like Back or a stick click.", save, max_keys=2)

    def _layers(self):
        return self.store.data["settings"].setdefault("layers", [])

    def _layer_keys_ok(self, hk, own):
        s = self.store.data["settings"]
        if any(sorted(l["keys"]) == sorted(hk) and l["id"] != own for l in self._layers()):
            self.toast("Another layer already uses that", WARN)
        elif hk in ([s.get("master_toggle_key")], s.get("panic_key")):
            self.toast("That's already your master or stop key", WARN)
        else:
            return True
        return False

    def _free_keys(self, hk):
        """A macro bound to a layer's own keys could never fire: clear it."""
        for x in self.store.data["macros"]:
            if sorted(x.get("hotkey") or []) == sorted(hk):
                x["hotkey"] = []

    def _layer_rekey(self, l):
        def save(hk):
            if self._layer_keys_ok(hk, l["id"]):
                l["keys"] = hk
                self._free_keys(hk)
                self.store.save()
                self.refresh()
        self.capture_combo("Layer button", f"Press the button for \u201c{l['name']}\u201d, or hold two together.",
                           save, max_keys=2)

    def _layer_delete(self, l):
        used = [m for m in self.store.data["macros"] if m.get("layer") == l["id"]]

        def yes():
            self.store.backup("before-delete-layer")
            for m in used:
                m["layer"], m["enabled"] = "base", False
                self.executor.stop_macro(m["id"])
            self.store.data["settings"]["layers"] = [x for x in self._layers() if x["id"] != l["id"]]
            self.store.save()
            self.refresh()
        self.confirm(f"Delete {l['name']}?", f"{len(used)} macro{'s' if len(used) != 1 else ''} on it move to the "
                     "normal layer, switched off. A backup is saved first.", "Delete", yes)

    def _one_hand(self, side):
        """A one-shot layer on one stick click plus four starter macros for that hand, all switched off."""
        left = side == "left"
        names = ("dpad_up", "dpad_right", "dpad_down", "dpad_left") if left else ("y", "b", "a", "x")
        key = "gamepad_l3" if left else "gamepad_r3"
        if not self._layer_keys_ok([key], None):
            return
        self.store.backup("before-one-hand")
        lid = f"l_{uuid.uuid4().hex[:6]}"
        self._layers().append({"id": lid, "name": f"{side.capitalize()} hand", "keys": [key], "mode": "sticky",
                               "pass": False})
        self._free_keys([key])
        for n, k in zip(names, ("space", "e", "r", "f")):
            self.store.data["macros"].append({
                "id": f"custom_{uuid.uuid4().hex[:8]}", "name": f"{side.capitalize()} hand: {pretty(k)}",
                "type": "simple", "profile": "global", "enabled": False, "hotkey": ["gamepad_" + n], "layer": lid,
                "humanize": False, "stage1": [{"type": "tap", "key": k, "hold_ms": 30}],
                "stage1_repeat_while_held": False})
        self.store.save()
        self.refresh()
        self.toast("Added a layer and 4 macros (switched off)", OK)

    # ------------------------------------------------------------------ explain / timing tools
    def explain_macro(self, m):
        mp = self._mappings(m)
        text = logic.explain(m, self.store.data, lambda k: pretty(k) + (f" ({pretty(mp[k])})" if k in mp else ""),
                             hotkey_text)
        top, i = self._modal(560)
        label(i, "In words", F["h2"]).pack(anchor="w")
        n = min(22, text.count("\n") + 2)
        t = tk.Text(i, bg=FIELD, fg=TEXT, relief="flat", font=F["body"], bd=0, height=n, width=64, wrap="word",
                    padx=px(12), pady=px(10), highlightthickness=1, highlightbackground=LINE, spacing1=px(2))
        t.insert("1.0", text)
        t.configure(state="disabled")
        t.pack(fill="both", expand=True, pady=(px(10), px(16)))
        r = tk.Frame(i, bg="#17181b")
        r.pack(fill="x")

        def copy_():
            self.clipboard_clear()
            self.clipboard_append(text)
            self.toast("Copied", OK)
        Btn(r, "Copy", ICONS["copy"], copy_, "primary").pack(side="right")
        Btn(r, "Close", None, top.destroy, "ghost").pack(side="right", padx=px(8))
        return text

    def timing_tools(self, m):
        lanes = [(t, sk) for sk, t in logic.lanes_of(m) if m.get(sk)]
        if not lanes:
            return self.toast("No steps to change", WARN)
        dv = self.store.data["delay_vars"]
        tick = self.tick_ms(m)
        st = {"lane": lanes[0][1], "tool": "quantize", "strength": 1.0, "grid": round(tick or 1000 / 120, 4),
              "pct": 100, "first": 1, "last": 0, "key": None, "ms": 0, "gap": 20}
        top, i = self._modal(620)
        label(i, "Timing tools", F["h2"]).pack(anchor="w")
        row = tk.Frame(i, bg="#17181b")
        row.pack(fill="x", pady=(px(10), 0))
        if len(lanes) > 1:
            Dropdown(row, st["lane"], lanes, lambda v: (st.update(lane=v, last=0, first=1, key=None), build()),
                     width=140, small=True).pack(side="left", padx=(0, px(8)))
        tools = [("Snap to grid", "quantize"), ("Change speed", "scale"), ("Shift one key", "shift"),
                 ("Remove chatter", "chatter"), ("Merge overlaps", "merge")]
        Dropdown(row, "quantize", tools, lambda v: (st.update(tool=v), build()), width=160, small=True).pack(
            side="left")
        opts = tk.Frame(i, bg="#17181b", height=px(40))
        opts.pack(fill="x", pady=(px(10), px(6)))
        about = label(i, "", F["small"], DIM, wraplength=px(560), justify="left")
        about.pack(anchor="w")
        prev = tk.Frame(i, bg="#17181b")
        prev.pack(fill="x", pady=(px(10), 0))
        summary = label(i, "", F["small"], MUTED)
        summary.pack(anchor="w", pady=(px(6), px(14)))
        r = tk.Frame(i, bg="#17181b")
        r.pack(fill="x")

        def result():
            steps, tool = m[st["lane"]], st["tool"]
            if tool == "quantize":
                return logic.quantize(steps, dv, st["grid"], st["strength"])
            if tool == "scale":
                return logic.scale(steps, dv, st["pct"] / 100, max(0, st["first"] - 1),
                                   (st["last"] or len(steps)) - 1)
            if tool == "shift":
                return logic.shift_lane(steps, dv, st["key"], st["ms"])
            if tool == "chatter":
                return logic.remove_chatter(steps, dv, st["gap"])
            return logic.merge_overlaps(steps, dv)

        def show():
            for w in prev.winfo_children():
                w.destroy()
            new = result()
            for name, steps in (("Now", m[st["lane"]]), ("After", new)):
                label(prev, name, F["small"], DIM).pack(anchor="w")
                MiniTimeline(prev, steps, dv, width=10, height=44).pack(fill="x", pady=(px(2), px(8)))
            a, b = logic.to_events(m[st["lane"]], dv), logic.to_events(new, dv)
            uses_var = any(x["type"] == "delay_var" for x in m[st["lane"]])
            n = len(a[0]) - len(b[0])
            summary.configure(text=f"{fmt_ms(round(a[1], 2))} \u2192 {fmt_ms(round(b[1], 2))}" +
                              (f"  ·  {n} inputs removed" if n > 0 else "") +
                              ("  ·  timing variables here become plain waits" if uses_var else ""))

        def num(key, unit, lo, hi, text):
            label(opts, text, F["small"], MUTED).pack(side="left", padx=(0, px(6)))

            def commit(v):
                try:
                    x = max(lo, min(hi, float(v)))
                except ValueError:
                    return
                if not top.winfo_exists():
                    return
                st[key] = int(x) if key in ("first", "last") else x
                show()
            e = entry(opts, f"{st[key]:g}", width=7, on_commit=commit)
            e.pack(side="left", ipady=px(4))
            e.bind("<KeyRelease>", lambda ev: commit(e.get()), add="+")
            label(opts, unit, F["small"], DIM).pack(side="left", padx=(px(6), px(16)))

        def build():
            for w in opts.winfo_children():
                w.destroy()
            steps = m[st["lane"]]
            st["last"] = st["last"] or len(steps)
            tool = st["tool"]
            if tool == "quantize":
                num("grid", "ms", 1, 1000, "Grid")
                for t, v in (("50%", 0.5), ("100%", 1.0)):
                    Btn(opts, t, variant="chip", small=True, active=st["strength"] == v,
                        command=lambda v=v: (st.update(strength=v), build())).pack(side="left", padx=(0, px(6)))
            elif tool == "scale":
                num("pct", "%", 1, 1000, "Length")
                num("first", "", 1, len(steps), "From step")
                num("last", "", 1, len(steps), "to")
            elif tool == "shift":
                keys = list(dict.fromkeys(x["key"] for x in steps if x.get("key")))
                st["key"] = st["key"] if st["key"] in keys else (keys[0] if keys else None)
                if keys:
                    Dropdown(opts, st["key"], [(pretty(k), k) for k in keys],
                             lambda v: (st.update(key=v), show()), width=150, small=True).pack(side="left",
                                                                                            padx=(0, px(12)))
                num("ms", "ms  (negative = earlier)", -60000, 60000, "Move by")
            elif tool == "chatter":
                num("gap", "ms", 1, 500, "Join presses closer than")
            about.configure(text={
                "quantize": "Moves every input to the nearest grid line. 50% goes half way. Holds keep at least one "
                            "grid step.", "scale": "Makes the waits longer or shorter. 200% = half speed.",
                "shift": "Moves every press of one key earlier or later and leaves the rest alone.",
                "chatter": "Joins quick double presses from a worn switch or a shaky hand into one press.",
                "merge": "A key pressed again while it's already down becomes one long press."}[tool])
            show()

        def apply():
            new = result()
            top.destroy()
            m[st["lane"]] = new
            self.sel_step.pop(st["lane"], None)
            self.store.save()
            self.refresh()
            self.toast("Timing changed. Ctrl+Z undoes it", OK)
        Btn(r, "Apply", None, apply, "primary").pack(side="right")
        Btn(r, "Cancel", None, top.destroy, "ghost").pack(side="right", padx=px(8))
        build()
        return {"state": st, "build": build, "apply": apply, "top": top}

    def _conditional_panel(self, body, m):
        b = Box(body, fill=CARD, radius=16, pad=20)
        b.pack(fill="x")
        i = b.inner
        label(i, "Direction picker", F["h2"]).pack(anchor="w")
        label(i, "When triggered, reads your left stick and runs the left or right version.", F["body"], MUTED).pack(
            anchor="w", pady=(px(2), px(16)))
        ids = [(x["name"], x["id"]) for x in self.store.data["macros"] if x["type"] != "conditional"]
        row = tk.Frame(i, bg=CARD)
        row.pack(fill="x")
        for side in ("left", "right"):
            c = tk.Frame(row, bg=CARD)
            c.pack(side="left", padx=(0, px(24)))
            label(c, f"Stick {side}", F["caps"], MUTED).pack(anchor="w", pady=(0, px(6)))
            Dropdown(c, m.get(side), ids, lambda v, s=side: self._set(m, s, v), width=260).pack(anchor="w")
        label(i, "Live stick", F["caps"], MUTED).pack(anchor="w", pady=(px(20), px(6)))
        self.stick_meter = tk.Canvas(i, height=px(44), bg=CARD, highlightthickness=0)
        self.stick_meter.pack(fill="x")
        self._stick_val = None

    def _draw_stick(self, x):
        c = self.stick_meter
        if not c or not c.winfo_exists():
            return
        w, h = c.winfo_width(), c.winfo_height()
        if w <= 1 or self._stick_val == (round(x, 2), w):
            return
        self._stick_val = (round(x, 2), w)
        c.delete("all")
        dz = self.store.data["settings"].get("stick_deadzone", 0.35)
        cy = h - px(12)
        rrect(c, 0, cy - px(5), w, cy + px(5), px(5), fill="#202227", outline="")
        mid = w / 2
        c.create_rectangle(mid - dz * mid, cy - px(5), mid + dz * mid, cy + px(5), fill="#26282d", outline="")
        xx = mid + x * (mid - px(10))
        side = "LEFT" if x < -dz else "RIGHT"
        col = W.grad_at(0.2) if abs(x) > dz else "#ffffff"
        c.create_oval(xx - px(9), cy - px(9), xx + px(9), cy + px(9), fill=col, outline="")
        c.create_text(w - px(4), px(8), text=f"→ runs {side}", fill=MUTED, font=F["small"], anchor="e")

    def _mappings(self, m):
        p = self.store.profile(m.get("profile"))
        return (p or {}).get("mappings", {})

    STEP_STYLE = {"press": ("#26282d", "#d7d9dd", "", "Press"),
                  "release": ("#1f2124", "#a9adb5", "", "Release"),
                  "tap": ("#2a1d14", "#ffb07a", "", "Tap"),
                  "delay": ("#202227", MUTED, "", "Wait"),
                  "delay_var": ("#33290f", "#fcd34d", "", "Wait"),
                  "text": ("#1b2420", "#8fd1b4", "", "Type"),
                  "mouse_move": ("#1f2124", "#a9adb5", "", "Move"),
                  "scroll": ("#202227", MUTED, "", "Scroll"),
                  "launch": ("#1b2420", "#8fd1b4", ICONS["game"], "Open"),
                  "open_url": ("#1b2420", "#8fd1b4", W.INFO, "Link"),
                  "window": ("#1b2420", "#8fd1b4", ICONS["layers"], "Window"),
                  "layout": ("#1b2420", "#8fd1b4", ICONS["layers"], "Layout"),
                  "clip": ("#1b2420", "#8fd1b4", ICONS["copy"], "Paste")}

    def build_stage(self, m, sk):
        holder = self.stage_boxes[sk]
        for w in holder.winfo_children():
            w.destroy()
        steps = m.setdefault(sk, [])
        dv = self.store.data["delay_vars"]
        mp = self._mappings(m)
        b = Box(holder, fill=CARD, radius=16, pad=20)
        b.pack(fill="x")
        i = b.inner
        hd = tk.Frame(i, bg=CARD)
        hd.pack(fill="x", pady=(0, px(14)))
        num = tk.Canvas(hd, width=px(28), height=px(28), bg=CARD, highlightthickness=0)
        grad_rrect(num, 0, 0, px(28), px(28), px(8))
        num.create_text(px(14), px(14), text=str([k for k, _ in logic.lanes_of(m)].index(sk) + 1), fill="#fff", font=F["semi"])
        num.pack(side="left")
        tt = tk.Frame(hd, bg=CARD)
        tt.pack(side="left", padx=px(12))
        title = dict(logic.lanes_of(m))[sk]
        mode, tick = logic.mode_of(m), self.tick_ms(m)
        label(tt, title, F["h2"]).pack(anchor="w")
        total = compute_bars(steps, dv)[2]
        hint = f"{len(steps)} steps  ·  {fmt_ms(total)}"
        if m["type"] == "staged" and sk == "stage2":
            hint += "  ·  runs if you keep holding, or press again within " \
                    f"{self.store.data['settings'].get('stage2_window_ms', 100)} ms"
        hint += {"hold_steps": "  ·  repeats until you let go; the current pass always finishes",
                 "release_steps": "  ·  runs once when you let go"}.get(sk, "")
        if mode == "latch":
            hint += "  ·  press the keys to hold and leave out the releases; they let go when you press again"
        elif mode == "toggle":
            hint += "  ·  repeats until you press again, or leave the game"
        label(tt, hint, F["small"], DIM).pack(anchor="w")
        rk = sk + "_repeat_while_held"
        if mode == "staged":
            Toggle(hd, m.get(rk), lambda v: (self._set(m, rk, v), self.build_stage(m, sk))).pack(side="right")
            label(hd, "Repeat while held", F["body"], MUTED).pack(side="right", padx=px(10))

        shorts = engine.short_taps(steps, dv, tick) if tick else []
        if shorts:
            n = len(shorts)
            self.tip(i, f"{n} key press{'es are' if n > 1 else ' is'} released in under one game tick ({tick:.1f} ms), so "
                        f"games can miss {'them' if n > 1 else 'it'}.", WARN,
                     action=lambda: self._fix_short(m, sk), action_text="Fix: hold for 1 tick").pack(
                fill="x", pady=(0, px(12)))

        info_row = tk.Frame(i, bg=CARD)
        info = label(info_row, "", F["small"], DIM, anchor="w")
        legend = label(info_row, W.INFO, F["iconsm"], DIM, cursor="question_arrow")
        W.Tooltip(legend, "Hover a bar for its exact timing. " + (
            f"Faint vertical lines are game ticks ({tick:.1f} ms); a highlighted outline marks a press shorter than "
            "one tick, which the game can miss." if tick else ""))

        def hov(msg):
            info.configure(text=msg or "", fg=(WARN if msg and "⚠" in msg else MUTED))
        PianoRoll(i, steps, dv, mp, on_hover=hov, tick=tick).pack(fill="x")
        info_row.pack(fill="x", pady=(px(6), px(12)))
        legend.pack(side="right")
        info.pack(side="left", fill="x", expand=True)

        sel = self.sel_step.get(sk)
        lst = tk.Frame(i, bg=CARD)
        lst.pack(fill="x")
        t = 0.0
        actions = ([("--", "Game actions")] + [(f"{pretty(a)}   ·   {pretty(k)}", a) for a, k in sorted(mp.items())]
                   if mp else []) + [("--", "Keys & mouse")] + [(pretty(k) if len(k) > 1 else k.upper(), k)
                                                                 for k in engine.OUTPUT_KEYS]
        var_opts = [(f"{pretty_var(k)}   ({v} ms)", k) for k, v in sorted(dv.items())]
        for idx, s in enumerate(steps):
            self._step_row(lst, m, sk, idx, s, t, sel == idx, actions, var_opts, dv, mp)
            if s["type"] == "delay":
                t += s.get("ms", 0)
            elif s["type"] == "delay_var":
                t += dv.get(s.get("var"), s.get("default_ms", 0))
            elif s["type"] == "tap":
                t += s.get("hold_ms", 10)
        if not steps:
            label(lst, "No steps yet. Add some below, or use Record steps.", F["body"], DIM).pack(anchor="w",
                                                                                                pady=px(8))

        add = tk.Frame(i, bg=CARD)
        add.pack(fill="x", pady=(px(14), 0))
        dk = "jump" if "jump" in mp else "space"
        for text, tpl in (("Press", {"type": "press", "key": dk}), ("Release", {"type": "release", "key": dk}),
                          ("Tap", {"type": "tap", "key": dk, "hold_ms": 10}), ("Wait", {"type": "delay", "ms": 10}),
                          ("Timing var", {"type": "delay_var", "var": next(iter(dv), ""),
                                          "default_ms": next(iter(dv.values()), 0)}),
                          ("Type text", {"type": "text", "text": "Hello"}),
                          ("Move mouse", {"type": "mouse_move", "x": 0, "y": 0}),
                          ("Scroll", {"type": "scroll", "clicks": 1})):
            Btn(add, text, ICONS["add"], lambda tpl=tpl: self._insert(m, sk, dict(tpl)), "dashed", small=True).pack(
                side="left", padx=(0, px(6)))
        if (self.store.profile(m.get("profile")) or {}).get("kind") == "app":
            more = Btn(add, "Desktop", ICONS["add"], None, "dashed", small=True)
            more.command = lambda: W.popup_menu(more, [(t, lambda tpl=tpl: self._insert(m, sk, dict(tpl)))
                                                       for t, tpl in self.DESKTOP_STEPS])
            more.pack(side="left")

    def _step_row(self, parent, m, sk, idx, s, at, selected, actions, var_opts, dv, mp):
        bgc = "#2a1d14" if selected else CARD
        row = tk.Frame(parent, bg=bgc, highlightthickness=1, highlightbackground=VIOLET_LINE if selected else bgc)
        row.pack(fill="x", pady=1)
        inner = tk.Frame(row, bg=bgc)
        inner.pack(fill="x", padx=px(8), pady=px(5))
        label(inner, f"{idx + 1:>2}", F["mono"], DIM, width=3, anchor="e").pack(side="left")
        ty = s["type"]
        cbg, cfg, glyph, kind = self.STEP_STYLE.get(ty, ("#202227", MUTED, "?", ty))
        ic = tk.Canvas(inner, width=px(30), height=px(30), bg=bgc, highlightthickness=0)
        rrect(ic, 0, 0, px(30), px(30), px(9), fill=cbg, outline="")
        ic.create_text(px(15), px(16), text=glyph, fill=cfg, font=F["iconsm"])
        ic.pack(side="left", padx=(px(10), px(12)))
        label(inner, kind, F["semi"], MUTED, width=7, anchor="w").pack(side="left")

        def upd(**kv):
            s.update(kv)
            self.store.save()
            self.build_stage(m, sk)

        def num_field(key, default, unit, width=6, lo=None):
            def commit(v):
                try:
                    n = float(v)
                    n = round(n, 2) if key in ("ms", "hold_ms") else int(n)
                    n = int(n) if n == int(n) else n
                except (ValueError, OverflowError):
                    return
                if lo is not None:
                    n = max(lo, n)
                if n != s.get(key, default):
                    upd(**{key: n})
            e = entry(inner, s.get(key, default), width=width, on_commit=commit)
            e.pack(side="left", ipady=px(5))
            if unit:
                label(inner, unit, F["small"], DIM).pack(side="left", padx=px(6))
            return e

        key_label = lambda v: (pretty(v) if len(v) > 1 else v.upper()) + (f"  ({pretty(mp[v])})" if v in mp else "")
        if ty in ("press", "release", "tap"):
            k = s["key"]
            dot = tk.Canvas(inner, width=px(10), height=px(10), bg=bgc, highlightthickness=0)
            dot.create_oval(0, 0, px(10), px(10), fill=key_color(k), outline="")
            dot.pack(side="left", padx=(0, px(8)))
            Dropdown(inner, k, actions, lambda v: upd(key=v), width=230, small=True, label_fn=key_label).pack(
                side="left")
            if ty == "tap":
                label(inner, "hold", F["small"], DIM).pack(side="left", padx=(px(12), px(6)))
                num_field("hold_ms", 10, "ms", lo=0)
        elif ty == "delay":
            num_field("ms", 0, "ms", lo=0)
            tick = self.tick_ms(m)
            if tick:
                label(inner, f"≈ {s.get('ms', 0) / tick:.1f} ticks", F["small"], DIM).pack(side="left", padx=px(6))
        elif ty == "delay_var":
            Dropdown(inner, s.get("var"), var_opts, lambda v: upd(var=v, default_ms=dv.get(v, 0)), width=300,
                     small=True, label_fn=lambda v: f"{pretty_var(v)}   ·   {dv.get(v, 0)} ms").pack(side="left")
        elif ty == "text":
            def commit_text(v):
                if v != s.get("text"):
                    upd(text=v)
            entry(inner, s.get("text", ""), width=34, on_commit=commit_text, justify="left").pack(side="left",
                                                                                                 ipady=px(5))
        elif ty == "mouse_move":
            label(inner, "x", F["small"], DIM).pack(side="left", padx=(0, px(6)))
            num_field("x", 0, "", width=5)
            label(inner, "y", F["small"], DIM).pack(side="left", padx=(px(10), px(6)))
            num_field("y", 0, "", width=5)
            Btn(inner, "Pick spot", "", lambda: self._pick_spot(upd), small=True).pack(side="left", padx=px(10))
        elif ty == "scroll":
            num_field("clicks", 1, "clicks  (negative = down)", width=4)
        elif ty in ("launch", "open_url", "window", "layout", "clip"):
            self.desktop_step_fields(inner, s, upd)
        btns = tk.Frame(inner, bg=bgc)
        btns.pack(side="right")
        Btn(btns, "", ICONS["up"], lambda: self._move(m, sk, idx, -1), "ghost", small=True).pack(side="left")
        Btn(btns, "", ICONS["down"], lambda: self._move(m, sk, idx, 1), "ghost", small=True).pack(side="left")
        Btn(btns, "", ICONS["delete"], lambda: self._del_step(m, sk, idx), "ghost", small=True).pack(side="left")
        label(inner, f"@ {round(at, 2):g} ms", F["mono"], DIM).pack(side="right", padx=px(14))

        def select(e):
            self.sel_step[sk] = None if self.sel_step.get(sk) == idx else idx
            self.build_stage(m, sk)
        for w in (row, inner, ic) + tuple(c for c in inner.winfo_children() if isinstance(c, tk.Label)):
            w.bind("<Button-1>", select)

    def _pick_spot(self, upd):
        self.toast("Point the mouse at the spot — capturing in 3 s", VIOLET)

        def grab():
            x, y = engine.cursor_pos()
            upd(x=x, y=y)
            self.toast(f"Captured {x}, {y}", OK)
        self.after(3000, grab)

    def _fix_short(self, m, sk):
        n = engine.fix_short_taps(m[sk], self.store.data["delay_vars"], math.ceil(self.tick_ms(m)),
                                  self.tick_ms(m))
        self.store.save()
        self.toast(f"Fixed {n} short tap{'s' if n != 1 else ''}", OK)
        self.refresh()

    def _insert(self, m, sk, step):
        steps = m.setdefault(sk, [])
        sel = self.sel_step.get(sk)
        i = len(steps) if sel is None else sel + 1
        steps.insert(i, step)
        self.sel_step[sk] = i
        self.store.save()
        self.build_stage(m, sk)

    def _move(self, m, sk, i, d):
        steps = m[sk]
        j = i + d
        if 0 <= j < len(steps):
            steps[i], steps[j] = steps[j], steps[i]
            self.sel_step[sk] = j
            self.store.save()
            self.build_stage(m, sk)

    def _del_step(self, m, sk, i):
        del m[sk][i]
        self.sel_step[sk] = None
        self.store.save()
        self.build_stage(m, sk)

    def duplicate(self, m):
        n = copy.deepcopy(m)
        n["id"] = f"custom_{uuid.uuid4().hex[:8]}"
        n["name"] = m["name"] + " (copy)"
        n["enabled"], n["hotkey"] = False, []
        ms = self.store.data["macros"]
        ms.insert(ms.index(m) + 1, n)
        self.store.save()
        self.toast("Duplicated", OK)
        self.go("editor", mid=n["id"])

    def delete_macro(self, m):
        def yes():
            self.store.backup("before-delete")
            self.executor.stop_macro(m["id"])
            self.store.data["macros"].remove(m)
            self.store.save()
            self.go("macros")
            self.toast(f"Deleted {m['name']} (backup saved)", DANGER)
        self.confirm("Delete macro?", f"“{m['name']}” will be removed. A backup is saved first, so you can restore it "
                     "from Settings → Backups.", "Delete", yes)

    def test(self, m):
        if m["id"] in self.executor.active:      # the button says Stop while the macro runs
            return self.executor.stop_macro(m["id"])
        CountDown(self, 3, lambda: self.executor.trigger(m, test_mode=True))
        self.log(f"Test: {m['name']} (switch to the game window)")

    # ------------------------------------------------------------------ export / import
    def check_timing(self, m):
        top, i = self._modal(460)
        label(i, "Timing check", F["h2"]).pack(anchor="w")
        msg = label(i, f"Playing “{m['name']}” a few times without pressing anything and measuring where each "
                    "input lands…", F["body"], MUTED, wraplength=px(410), justify="left")
        msg.pack(anchor="w", pady=(px(8), px(14)))
        out = tk.Frame(i, bg=bg_of(i))
        out.pack(fill="x")
        r = tk.Frame(i, bg=bg_of(i))
        r.pack(fill="x", pady=(px(16), 0))
        Btn(r, "Close", None, top.destroy, "ghost").pack(side="right")

        def done(res):
            if not top.winfo_exists():
                return
            if not res:
                return msg.configure(text="This macro has no timed inputs to check.")
            good = res["worst"] < 2.0
            msg.configure(text=(f"Checked {res['inputs']} inputs over {res['runs']} runs. " +
                                ("Every input landed well inside one game tick (8.3 ms) — timing on this PC is solid."
                                 if good else "Some inputs landed late. Close heavy background apps (browsers, "
                                 "recorders) and check again.")))
            for k, v in (("Average error", f"{res['avg']:.3f} ms"), ("Half of inputs within", f"{res['p50']:.3f} ms"),
                         ("95% of inputs within", f"{res['p95']:.3f} ms"),
                         ("99% of inputs within", f"{res['p99']:.3f} ms"),
                         ("Worst", f"{res['worst']:.3f} ms"), ("Within 1 ms", f"{res['within_1ms'] * 100:.1f}%")):
                row = tk.Frame(out, bg=bg_of(out))
                row.pack(fill="x", pady=px(2))
                label(row, k, F["body"], MUTED).pack(side="left")
                label(row, v, F["mono"], TEXT if good or k != "Worst" else WARN).pack(side="right")
            label(out, "Measures this PC's scheduling. Timing → Timing lab also measures how fast Windows delivers input.",
                  F["small"], DIM, wraplength=px(410), justify="left").pack(anchor="w", pady=(px(10), 0))

        def work():
            res = engine.timing_check(self.store.data, m)
            self.events.put(("call", lambda: done(res)))
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------------ macro packs (shared from the repo)
    def browse_packs(self):
        top, i = self._modal(540)
        label(i, "Macro packs", F["h2"]).pack(anchor="w")
        label(i, "Ready-made macros shared on the Overclutch GitHub page. Installed macros start switched off.",
              F["body"], MUTED, wraplength=px(480), justify="left").pack(anchor="w", pady=(px(6), px(14)))
        lst = tk.Frame(i, bg=bg_of(i))
        lst.pack(fill="x")
        status = label(lst, "Loading…", F["body"], DIM)
        status.pack(anchor="w")
        r = tk.Frame(i, bg=bg_of(i))
        r.pack(fill="x", pady=(px(16), 0))
        Btn(r, "Close", None, top.destroy, "ghost").pack(side="right")

        def show(index, err):
            if not top.winfo_exists():
                return
            status.destroy()
            if err:
                return label(lst, f"Couldn't load packs: {err}" if isinstance(err, ValueError) else
                             "Couldn't load packs. Are you online?", F["body"], WARN).pack(anchor="w")
            index, signed = index
            label(lst, "Signed by the Overclutch project." if signed else
                  "Checked against its published fingerprint, but not signed yet.", F["small"], DIM).pack(
                anchor="w", pady=(0, px(8)))
            have = self.store.data["settings"].get("packs") or {}
            for pk in index["packs"]:
                row = tk.Frame(lst, bg=CARD, highlightthickness=1, highlightbackground=LINE)
                row.pack(fill="x", pady=(0, px(8)))
                t = tk.Frame(row, bg=CARD)
                t.pack(side="left", fill="x", expand=True, padx=px(12), pady=px(10))
                label(t, pk.get("name", "Pack"), F["semi"]).pack(anchor="w")
                label(t, pk.get("description", ""), F["small"], MUTED, wraplength=px(330), justify="left").pack(
                    anchor="w")
                mine = have.get(pk.get("id"))
                new = mine and updater.parse_version(pk.get("version", "1")) > updater.parse_version(mine)
                sub = [f"Version {pk.get('version', '1')}"] + ([registry.TIER_TEXT[pk["risk"]]] if pk.get("risk") in
                                                               registry.TIERS else []) + \
                      ([f"You have {mine}"] if mine else [])
                label(t, "  ·  ".join(sub), F["small"], DIM).pack(anchor="w")
                b = Btn(row, "Update" if new else "Install again" if mine else "Install", None,
                        lambda pk=pk: self._install_pack(pk), small=True)
                b.pack(side="right", padx=px(12))
                if mine:
                    W.Tooltip(b, "Adds fresh copies. The ones you already have stay as they are.")

        def work():
            try:
                raw = updater.fetch_pack("index.json")
                sig = updater.fetch_pack("index.json.minisig").decode("utf-8") if registry.PUBLIC_KEY else ""
                index = registry.load_index(raw, sig)
                self.events.put(("call", lambda: show(index, None)))
            except Exception as ex:
                self.events.put(("call", lambda ex=ex: show(None, ex)))
        threading.Thread(target=work, daemon=True).start()

    def _install_pack(self, pk):
        def work():
            try:
                raw = updater.fetch_pack(pk["file"])
                err = registry.check_pack(pk, raw, APP_VERSION, self.policy)
                if err:
                    raise ValueError(err)
                doc = json.loads(raw)
                self.events.put(("call", lambda: done(doc, None)))
            except Exception as ex:
                self.events.put(("call", lambda ex=ex: done(None, ex)))

        def done(doc, err):
            if err or not doc:
                why = f": {err}" if isinstance(err, ValueError) else ""
                return self.toast(f"Couldn't install {pk.get('name', 'pack')}{why}", DANGER)
            self.store.backup("before-pack")
            n = self._import_doc(doc)
            self.store.data["settings"].setdefault("packs", {})[pk.get("id", pk["file"])] = str(pk.get("version", "1"))
            self.store.save()
            self.go("macros")
            self.toast(f"Installed {pk.get('name', 'pack')}: {n} macros (off until you enable them)", OK)
        threading.Thread(target=work, daemon=True).start()

    def export_macro(self, m):
        name = "".join(c for c in m["name"] if c.isalnum() or c in " -_()").strip() or "macro"
        path = filedialog.asksaveasfilename(parent=self, title="Export macro", defaultextension=".ocmacro",
                                            initialfile=name + ".ocmacro",
                                            filetypes=[("Overclutch macro", "*.ocmacro *.gmamacro"), ("JSON", "*.json")])
        if not path:
            return
        dv, mp = self.store.data["delay_vars"], self._mappings(m)
        steps = logic.all_steps(m)
        pack_macros = [m]
        if m["type"] in ("conditional", "flow"):
            pack_macros += logic.clips_of(m, self.store.get)
            for x in pack_macros[1:]:
                steps += logic.all_steps(x)
        p = self.store.profile(m.get("profile")) or {}
        doc = {"format": "overclutch-macro", "version": 1, "macros": pack_macros,
               "delay_vars": {s["var"]: dv.get(s["var"], 0) for s in steps if s["type"] == "delay_var"},
               "mappings": {s["key"]: mp[s["key"]] for s in steps if s.get("key") in mp},
               "profile": {"name": p.get("name", "Global"), **{k: p.get(k, []) for k in ("exes", "titles", "classes", "exclude")},
                           "kind": p.get("kind", "game"), "grid": p.get("grid", 120)}}
        doc["layers"] = [l for l in self._layers() if any(x.get("layer") == l["id"] for x in pack_macros)]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2)
        self.toast(f"Exported {os.path.basename(path)}", OK)

    def import_macros(self):
        paths = filedialog.askopenfilenames(parent=self, title="Import macros",
                                            filetypes=[("Overclutch macro", "*.ocmacro *.gmamacro"), ("JSON", "*.json")])
        if not paths:
            return
        self.store.backup("before-import")
        d, count = self.store.data, 0
        for path in paths:
            try:
                with open(path, encoding="utf-8") as f:
                    doc = json.load(f)
                if doc.get("format") not in ("overclutch-macro", "gma-rebuild-macro"):
                    raise ValueError("not an Overclutch macro file")
            except Exception as ex:
                self.toast(f"Couldn't import {os.path.basename(path)}: {ex}", DANGER)
                continue
            count += self._import_doc(doc)
        self.store.save()
        self.go("macros")
        self.toast(f"Imported {count} macro{'s' if count != 1 else ''} (off until you enable them)", OK)

    def _import_doc(self, doc):
        """Add the macros from an .ocmacro document (file or pack). Returns how many."""
        d, count = self.store.data, 0
        doc = copy.deepcopy(doc)
        cut = registry.drop_unsafe(doc)      # a file from someone else may not start programs or open links
        if cut:
            self.log(f"Left out {cut} step{'s' if cut != 1 else ''} that open programs, links or layouts")
        pinfo = doc.get("profile") or {}
        p = next((x for x in d["profiles"] if x["name"].lower() == pinfo.get("name", "").lower()), None)
        if not p:
            p = {"id": f"p_{uuid.uuid4().hex[:6]}", "name": pinfo.get("name", "Imported"),
                 "exes": pinfo.get("exes", []), "enabled": True, "mappings": {},
                 "kind": "app" if pinfo.get("kind") == "app" else "game",
                 "grid": pinfo["grid"] if pinfo.get("grid") in GRIDS else 120}
            for k in ("titles", "classes", "exclude"):
                # a stranger's regular expression could hang the app, so only plain text comes in
                p[k] = [str(v)[:120] for v in pinfo.get(k) or [] if not logic.is_regex(str(v))][:20]
                if len(p[k]) != len(pinfo.get(k) or []):
                    p["enabled"] = False
            d["profiles"].append(p)
        for k, v in (doc.get("mappings") or {}).items():
            p.setdefault("mappings", {}).setdefault(k, v)
        for k, v in (doc.get("delay_vars") or {}).items():
            d["delay_vars"].setdefault(k, v)
        idmap = {x["id"]: f"custom_{uuid.uuid4().hex[:8]}" for x in doc.get("macros", [])}
        for x in doc.get("macros", []):
            x = copy.deepcopy(x)
            x["id"] = idmap[x["id"]]
            for side in ("left", "right"):
                if x.get(side) in idmap:
                    x[side] = idmap[x[side]]
            if registry.check_flow(x.get("flow") or [], x.get("name", "")):
                x["flow"] = []
            for b in logic.walk(x.get("flow")):
                if b.get("b") == "clip":
                    b["macro"] = idmap.get(b.get("macro"), "")
            x["profile"], x["enabled"] = p["id"], False
            lay = x.get("layer") or "base"
            if lay not in ("base", "mod") and not logic.layer_by_id(d["settings"], lay):
                theirs = next((l.get("name") for l in doc.get("layers") or [] if l.get("id") == lay), None)
                mine = next((l["id"] for l in self._layers() if l["name"] == theirs), "base")
                x["layer"] = mine
            d["macros"].append(x)
            count += 1
        return count

    # ------------------------------------------------------------------ recorder
    def start_recording(self, into=None):
        if self.rec:
            return
        self._prac_stop()
        self.executor.suspended = True
        self.rec = {"into": into, "t0": time.time()}
        self.rec_pill = RecordPill(self, self.stop_recording)
        self.inputs.start_recording()
        self.log("Recording started")

    def stop_recording(self, via_hotkey=False):
        if not self.rec:
            return
        ev = self.inputs.stop_recording()
        info, self.rec = self.rec, None
        self.executor.suspended = False
        if self.rec_pill and self.rec_pill.top.winfo_exists():
            self.rec_pill.top.destroy()
        self.rec_pill = None
        rk = set(self.store.data["settings"].get("record_hotkey") or [])
        # drop the record-hotkey keys at the start and end
        others = [e for e in ev if e[1] not in rk]
        if others:
            t_first = min(e[0] for e in others if e[2]) if any(e[2] for e in others) else others[0][0]
            t_last = max(e[0] for e in others)
            ev = [e for e in ev if not (e[1] in rk and (e[0] <= t_first or e[0] >= t_last))]
        else:
            ev = []
        if not via_hotkey:
            # remove the final click on the Stop button
            downs = [i for i, e in enumerate(ev) if e[1] == "mouse_left" and e[2]]
            if downs:
                ev = ev[:downs[-1]] + [e for e in ev[downs[-1]:] if e[1] != "mouse_left"]
        steps = self._tidy(engine.events_to_steps(ev))
        self.log(f"Recording stopped — {len(steps)} steps")
        if not steps:
            self.toast("Nothing recorded", WARN)
            return
        if info["into"]:
            m = info["into"]
            m.setdefault("stage1", []).extend(steps)
            self.store.save()
            self.go("editor", mid=m["id"])
            self.toast(f"Added {len(steps)} recorded steps", OK)
        else:
            self.new_macro(steps, "Recorded " + time.strftime("%H:%M"))
            self.toast(f"Recorded {len(steps)} steps", OK)

    @staticmethod
    def _tidy(steps):
        held, out = [], []
        for s in steps:
            if s["type"] == "release" and s["key"] not in held:
                continue  # key was already down before recording started
            if s["type"] == "press":
                if s["key"] in held:
                    continue
                held.append(s["key"])
            elif s["type"] == "release":
                held.remove(s["key"])
            out.append(s)
        out += [{"type": "release", "key": k} for k in held]
        while out and out[-1]["type"] == "delay":
            out.pop()
        return out

    # ------------------------------------------------------------------ profiles page
    def page_profiles(self):
        sc, body = self.new_scroll()
        head = self.header(body, "Games & Apps", "Macros here only fire while that game or app is in front, and they "
                                                 "win over Global macros on the same button.")
        Btn(head, "New game / app", ICONS["add"], self._new_profile, "primary").pack(side="right", anchor="s")
        act = engine.active_now(self.store.data, self.inputs)
        counts = {}
        for m in self.store.data["macros"]:
            counts[m.get("profile")] = counts.get(m.get("profile"), 0) + 1
        for p in self.profiles():
            b = Box(body, fill=CARD, radius=16, pad=20)
            b.pack(fill="x", pady=(0, px(12)))
            i = b.inner
            top = tk.Frame(i, bg=CARD)
            top.pack(fill="x")
            ic = tk.Canvas(top, width=px(40), height=px(40), bg=CARD, highlightthickness=0)
            if p["id"] == "global":
                rrect(ic, 0, 0, px(40), px(40), px(12), fill="#202227", outline="")
                ic.create_text(px(20), px(21), text="", fill=MUTED, font=F["icon"])
            else:
                grad_rrect(ic, 0, 0, px(40), px(40), px(12))
                ic.create_text(px(20), px(21), text=ICONS["game"], fill="#fff", font=F["icon"])
            ic.pack(side="left")
            tt = tk.Frame(top, bg=CARD)
            tt.pack(side="left", padx=px(14), fill="x", expand=True)
            if p["id"] == "global":
                label(tt, p["name"], F["h2"]).pack(anchor="w")
            else:
                ne = tk.Entry(tt, bg=CARD, fg=TEXT, insertbackground=TEXT, relief="flat", font=F["h2"], bd=0,
                              highlightthickness=0, width=28)
                ne.insert(0, p["name"])
                ne.pack(anchor="w")

                def rn(e=None, p=p, ne=ne):
                    v = ne.get().strip()
                    if v and v != p["name"]:
                        p["name"] = v
                        self.store.save()
                ne.bind("<FocusOut>", rn)
                ne.bind("<Return>", lambda e, rn=rn: (rn(), self.focus_set()))
            n = counts.get(p["id"], 0)
            sub = f"{n} macro{'s' if n != 1 else ''}" + ("  ·  works in every app" if p["id"] == "global" else "")
            label(tt, sub, F["small"], DIM).pack(anchor="w")
            Toggle(top, p.get("enabled", True), lambda v, p=p: (p.update(enabled=v), self.store.save())).pack(
                side="right")
            if p["id"] in act and logic.scope_rank(p):
                Badges(top, [("Active now", "teal")]).pack(side="right", padx=px(12))
            if p["id"] == "global":
                continue
            apps = tk.Frame(i, bg=CARD)
            apps.pack(fill="x", pady=(px(16), 0))
            label(apps, "Runs while one of these is in front", F["caps"], MUTED).pack(anchor="w", pady=(0, px(8)))
            row = tk.Frame(apps, bg=CARD)
            row.pack(fill="x")
            for exe in p.get("exes", []):
                chip = tk.Frame(row, bg="#1d1f23", highlightthickness=1, highlightbackground=LINE_HI)
                chip.pack(side="left", padx=(0, px(8)))
                label(chip, exe, F["smallsemi"], TEXT).pack(side="left", padx=(px(10), px(2)), pady=px(5))
                x = label(chip, ICONS["close"], F["iconsm"], DIM, cursor="hand2")
                x.pack(side="left", padx=(px(2), px(8)))
                x.bind("<Button-1>", lambda e, p=p, exe=exe: (p["exes"].remove(exe), self.store.save(),
                                                              self.go("profiles")))
            if not logic.scope_rank(p):
                label(row, "No apps yet — acts like Global until you add one.", F["small"], WARN).pack(
                    side="left", padx=(0, px(10)))
            Btn(row, "Add running app", ICONS["add"], lambda p=p: self._pick_app(p), "dashed", small=True).pack(
                side="left")
            Btn(row, "Type .exe name", None, lambda p=p: self.prompt(
                "Add app", "Program file name, e.g. RocketLeague.exe",
                lambda v, p=p: self._add_exe(p, v), "Add"), "ghost", small=True).pack(side="left", padx=px(6))
            rules = [f"title has {t}" for t in p.get("titles") or []] + \
                    [f"class is {c}" for c in p.get("classes") or []] + [f"not {x}" for x in p.get("exclude") or []]
            if rules:
                label(apps, "Also: " + "  ·  ".join(rules), F["small"], MUTED, wraplength=px(760),
                      justify="left").pack(anchor="w", pady=(px(8), 0))
            self._risk_row(i, p)
            act_row = tk.Frame(i, bg=CARD)
            act_row.pack(fill="x", pady=(px(14), 0))
            Dropdown(act_row, p.get("grid", 120), [("No tick grid", 0)] + [(f"{h} ticks per second", h)
                                                                          for h in GRIDS if h],
                     lambda v, p=p: (p.update(grid=v), self.store.save()), width=160, small=True).pack(
                side="left", padx=(0, px(6)))
            Btn(act_row, "Key bindings", ICONS["keys"], lambda p=p: self._open_keys(p["id"]), small=True).pack(
                side="left")
            Btn(act_row, "More rules", None, lambda p=p: self._context_rules(p), "ghost", small=True).pack(
                side="left", padx=(px(6), 0))
            on = (p.get("stick") or {}).get("on")
            if p.get("kind") != "app" or on:
                Btn(act_row, "Stick to keys" + (" (on)" if on else ""), None, lambda p=p: self._stick_setup(p),
                    "ghost", small=True).pack(side="left", padx=(px(6), 0))
            flick = (p.get("flick") or {}).get("on")
            if self.mod("flick") and (flick or p.get("kind") != "app" and logic.scope_rank(p)):
                Btn(act_row, "Flick stick" + (" (on)" if flick else ""), None, lambda p=p: self._flick_setup(p),
                    "ghost", small=True).pack(side="left", padx=(px(6), 0))
            Btn(act_row, "View macros", None, lambda p=p: (setattr(self, "profile_filter", p["id"]),
                                                           self.go("macros")), "ghost", small=True).pack(
                side="left", padx=px(6))
            Btn(act_row, "Delete", ICONS["delete"], lambda p=p: self._del_profile(p), "danger", small=True).pack(
                side="right")
        label(body, f"In front right now: {self.inputs.fg_exe or 'unknown'}  ·  "
              f"{self.inputs.fg_title[:60]}  ·  {self.inputs.fg_class[:40]}", F["small"], DIM).pack(anchor="w",
                                                                                                  pady=px(6))

    def _open_keys(self, pid):
        self.keys_profile = pid
        self.go("keys")

    def _new_profile(self):
        top, i = self._modal()
        kind = {"v": "game"}
        label(i, "New game or app", F["h2"]).pack(anchor="w")
        label(i, "Name it (e.g. Fortnite, Photoshop)", F["body"], MUTED).pack(anchor="w", pady=(px(6), px(12)))
        e = entry(i, "", width=30, justify="left")
        e.pack(fill="x", ipady=px(7))
        e.focus_set()
        ch = tk.Frame(i, bg="#17181b")
        ch.pack(fill="x", pady=(px(12), px(4)))
        chips = {}
        about = label(i, "", F["small"], DIM)

        def pick(k):
            kind["v"] = k
            for n, b in chips.items():
                b.set(active=n == k)
            about.configure(text="Tick grid, short-press warnings and controller options." if k == "game" else
                            "Plain milliseconds, without the game extras.")
        for k, t in (("game", "Game"), ("app", "Desktop app")):
            chips[k] = Btn(ch, t, variant="chip", small=True, command=lambda k=k: pick(k))
            chips[k].pack(side="left", padx=(0, px(6)))
        about.pack(anchor="w")
        pick("game")

        def ok(ev=None):
            name = e.get().strip()
            if name:
                top.destroy()
                self.profiles().append({"id": f"p_{uuid.uuid4().hex[:6]}", "name": name, "exes": [], "enabled": True,
                                        "mappings": {}, "kind": kind["v"], "grid": 120 if kind["v"] == "game" else 0})
                self.store.save()
                self.go("profiles")
        e.bind("<Return>", ok)
        r = tk.Frame(i, bg="#17181b")
        r.pack(fill="x", pady=(px(18), 0))
        Btn(r, "Create", None, ok, "primary").pack(side="right")
        Btn(r, "Cancel", None, top.destroy, "ghost").pack(side="right", padx=px(8))

    def _context_rules(self, p):
        top, i = self._modal(540)
        label(i, f"When is {p['name']} active?", F["h2"]).pack(anchor="w")
        label(i, "Each box you fill in must match. Separate choices with commas. Plain text means \u201ccontains\u201d; "
                 "put /slashes/ around a regular expression.", F["body"], MUTED, wraplength=px(480),
              justify="left").pack(anchor="w", pady=(px(6), px(8)))
        ents = {}
        for k, t in (("titles", "Window title"), ("classes", "Window class"),
                     ("exclude", "Never when (title text or program.exe)")):
            label(i, t, F["small"], MUTED).pack(anchor="w", pady=(px(8), px(3)))
            ents[k] = entry(i, ", ".join(p.get(k) or []), width=52, justify="left")
            ents[k].pack(fill="x", ipady=px(6))
        err = label(i, "", F["small"], DANGER)
        err.pack(anchor="w", pady=(px(8), 0))

        def split(txt):      # commas inside /a regex/ don't count
            out, cur, rx = [], "", False
            for c in txt:
                if c == "/" and (rx or not cur.strip()):
                    rx = not rx
                if c == "," and not rx:
                    out.append(cur)
                    cur = ""
                else:
                    cur += c
            return [x.strip() for x in out + [cur] if x.strip()]

        def ok():
            new = {k: split(e.get()) for k, e in ents.items()}
            bad = next((f"{x}: {logic.pattern_error(x)}" for v in new.values() for x in v
                        if logic.pattern_error(x)), None)
            if bad:
                return err.configure(text="Bad pattern " + bad)
            top.destroy()
            p.update(new)
            self.store.save()
            self.go("profiles")
        r = tk.Frame(i, bg="#17181b")
        r.pack(fill="x", pady=(px(12), 0))
        Btn(r, "Save", None, ok, "primary").pack(side="right")
        Btn(r, "Cancel", None, top.destroy, "ghost").pack(side="right", padx=px(8))
        return ents, ok

    def _stick_setup(self, p):
        c = {**logic.STICK_DEFAULTS, **(p.get("stick") or {})}
        top, i = self._modal(560)
        label(i, f"Stick to keys in {p['name']}", F["h2"]).pack(anchor="w")
        label(i, "Moves with the stick in games that only read the keyboard.", F["body"], MUTED).pack(
            anchor="w", pady=(px(6), px(10)))
        body = tk.Frame(i, bg="#17181b")
        body.pack(fill="x")

        def row(text):
            r = tk.Frame(body, bg="#17181b")
            r.pack(fill="x", pady=px(5))
            label(r, text, F["body"], TEXT).pack(side="left")
            return r

        def slider(text, key, lo, hi, fmt, scale=1):
            r = row(text)
            vl = label(r, fmt(c[key]), F["semi"], TEXT, width=8, anchor="e")
            vl.pack(side="right")

            def ch(v, final):
                c[key] = v / scale if scale != 1 else int(v)
                vl.configure(text=fmt(c[key]))
            Slider(r, lo * scale, hi * scale, c[key] * scale, ch, width=px(230)).pack(side="right", padx=px(12))
        pct = lambda v: f"{v * 100:.0f}%"
        keys = [(pretty(k) if len(k) > 1 else k.upper(), k) for k in engine.OUTPUT_KEYS]

        def build():
            for w in body.winfo_children():
                w.destroy()
            Toggle(row("On"), c["on"], lambda v: c.update(on=v)).pack(side="right")
            Dropdown(row("Stick"), c["stick"], [("Left stick", "left"), ("Right stick", "right")],
                     lambda v: c.update(stick=v), width=170, small=True).pack(side="right")
            Dropdown(row("Style"), c["mode"], [("Pulse with tilt", "pwm"), ("Just directions", "digital")],
                     lambda v: (c.update(mode=v), build()), width=170, small=True).pack(side="right")
            slider("Deadzone", "deadzone", 0.05, 0.6, pct, 100)
            if c["mode"] == "pwm":
                slider("Full speed from", "full", 0.65, 1.0, pct, 100)
                slider("Pulse length", "period", 50, 200, lambda v: f"{v} ms")
            else:
                Dropdown(row("Directions"), c["sectors"], [("8 directions", 8), ("4 directions", 4)],
                         lambda v: c.update(sectors=v), width=170, small=True).pack(side="right")
            for d in ("up", "down", "left", "right"):
                Dropdown(row(d.capitalize()), c[d], keys, lambda v, d=d: c.update({d: v}), width=170,
                         small=True).pack(side="right")
        build()

        def ok():
            top.destroy()
            p["stick"] = c
            self.store.save()
            self.go("profiles")
        r = tk.Frame(i, bg="#17181b")
        r.pack(fill="x", pady=(px(14), 0))
        Btn(r, "Save", None, ok, "primary").pack(side="right")
        Btn(r, "Cancel", None, top.destroy, "ghost").pack(side="right", padx=px(8))
        return c, build, ok

    def _add_exe(self, p, v):
        v = os.path.basename(v.strip().strip('"'))
        if v:
            if not v.lower().endswith(".exe"):
                v += ".exe"
            if v.lower() not in [e.lower() for e in p["exes"]]:
                p["exes"].append(v)
                self.store.save()
            self.go("profiles")

    def _pick_app(self, p):
        apps = [(e, t) for e, t in engine.open_apps() if e.lower() not in ("python.exe", "pythonw.exe")]
        m = tk.Menu(self, tearoff=0, bg="#1d1f23", fg=TEXT, activebackground=VIOLET, activeforeground="#fff", bd=0,
                    font=F["body"])
        if not apps:
            m.add_command(label="No other app windows open", state="disabled")
        for exe, title in apps:
            m.add_command(label=f"{exe}   —   {title[:50]}", command=lambda e=exe: self._add_exe(p, e))
        m.tk_popup(self.winfo_pointerx(), self.winfo_pointery())

    def _del_profile(self, p):
        n = sum(1 for m in self.store.data["macros"] if m.get("profile") == p["id"])

        def yes():
            self.store.backup("before-delete-profile")
            for m in self.store.data["macros"]:
                if m.get("profile") == p["id"]:
                    m["profile"] = "global"
                    m["enabled"] = False
            self.profiles().remove(p)
            self.store.save()
            self.go("profiles")
        self.confirm(f"Delete {p['name']}?", f"Its {n} macro{'s' if n != 1 else ''} move to Global (turned off) and "
                     "its key bindings are removed. A backup is saved first.", "Delete", yes)

    # ------------------------------------------------------------------ key bindings page
    def page_keys(self):
        sc, body = self.new_scroll()
        p = self.store.profile(self.keys_profile) or self.profiles()[0]
        Btn(body, "Games & Apps", ICONS["back"], lambda: self.go("profiles"), "ghost", small=True).pack(
            anchor="w", pady=(0, px(10)))
        self.header(body, "Key Bindings", "Name game actions once, then use the names in macros. If you rebind a "
                                          "key in-game, change it here and every macro follows.")
        pr = tk.Frame(body, bg=BG)
        pr.pack(fill="x", pady=(0, px(14)))
        for q in self.profiles():
            Btn(pr, q["name"], ICONS["game"], variant="chip", small=True, active=q["id"] == p["id"],
                command=lambda q=q: self._open_keys(q["id"])).pack(side="left", padx=(0, px(6)))
        mp = p.setdefault("mappings", {})
        uses = {}
        for m in self.store.data["macros"]:
            if m.get("profile") != p["id"]:
                continue
            for s in logic.all_steps(m):
                if s.get("key"):
                    uses.setdefault(s["key"], set()).add(m["id"])
        if mp:
            b = Box(body, fill=CARD, radius=16, pad=8)
            b.pack(fill="x")
            for n, (act, key) in enumerate(sorted(mp.items(), key=lambda kv: (-len(uses.get(kv[0], ())), kv[0]))):
                if n:
                    tk.Frame(b.inner, bg=LINE, height=1).pack(fill="x", padx=px(12))
                r = tk.Frame(b.inner, bg=CARD)
                r.pack(fill="x", padx=px(14), pady=px(10))
                dot = tk.Canvas(r, width=px(12), height=px(12), bg=CARD, highlightthickness=0)
                dot.create_oval(0, 0, px(12), px(12), fill=key_color(act), outline="")
                dot.pack(side="left", padx=(0, px(14)))
                t = tk.Frame(r, bg=CARD)
                t.pack(side="left", fill="x", expand=True)
                label(t, pretty(act), F["semi"]).pack(anchor="w")
                u = len(uses.get(act, ()))
                label(t, f"Used by {u} macro{'s' if u != 1 else ''}" if u else "Not used by any macro", F["small"],
                      DIM).pack(anchor="w")
                Btn(r, "", ICONS["delete"], lambda a=act: (mp.pop(a), self.store.save(), self.go("keys")), "ghost",
                    small=True).pack(side="right", padx=(px(8), 0))
                KeyButton(r, key, lambda v, a=act: self._map(mp, a, v), self).pack(side="right")
        else:
            self.tip(body, f"{p['name']} has no named actions. Macros here use keys directly, which is fine for "
                           "general use. Add actions if you want to rebind keys in one place.", VIOLET).pack(fill="x")
        Btn(body, "Add action", ICONS["add"], lambda: self._add_action(mp), "dashed", small=True).pack(anchor="w",
                                                                                                    pady=px(14))
        label(body, "Click a key, then press the key or mouse button you use in-game. Esc cancels.", F["small"],
              DIM).pack(anchor="w")

    def _map(self, mp, act, v):
        mp[act] = v
        self.store.save()
        self.toast(f"{pretty(act)} → {pretty(v)}", OK)

    def _add_action(self, mp):
        def done(name):
            name = name.strip().lower().replace(" ", "_")
            if name and name not in mp:
                mp[name] = "space"
                self.store.save()
                self.go("keys")
        self.prompt("New action", "Name for the game action (e.g. ball_cam)", done, "Create")

    # ------------------------------------------------------------------ timing page
    def page_timing(self):
        sc, body = self.new_scroll()
        head = self.header(body, "Timing", "Shared timing values. Changes apply instantly — no restart needed.")
        Btn(head, "Timing lab", None, lambda: self.go("lab")).pack(side="right", anchor="s")
        dv = self.store.data["delay_vars"]
        users = {}
        for m in self.store.data["macros"]:
            for s in logic.all_steps(m):
                if s["type"] == "delay_var":
                    users.setdefault(s["var"], set()).add(m["name"])
        groups = {}
        for k in dv:
            g = ("Wall Dash (Tight)" if k.startswith("wd_") else "Horse Dash" if k.startswith("horse") else
                 "Flicks" if any(x in k for x in ("breezi", "mawkzy", "zap")) else "Shared")
            groups.setdefault(g, []).append(k)
        for g in ("Wall Dash (Tight)", "Horse Dash", "Flicks", "Shared"):
            if g not in groups:
                continue
            label(body, g, F["caps"], MUTED).pack(anchor="w", pady=(px(10), px(8)))
            b = Box(body, fill=CARD, radius=16, pad=8)
            b.pack(fill="x", pady=(0, px(10)))
            for n, k in enumerate(sorted(groups[g], key=lambda k: (VAR_ORDER.index(k) if k in VAR_ORDER else 99, k))):
                if n:
                    tk.Frame(b.inner, bg=LINE, height=1).pack(fill="x", padx=px(12))
                self._var_row(b.inner, k, dv, sorted(users.get(k, ())))
        Btn(body, "Add timing variable", ICONS["add"], self._add_var, "dashed", small=True).pack(anchor="w",
                                                                                              pady=px(10))

    def _var_row(self, parent, k, dv, used):
        r = tk.Frame(parent, bg=CARD)
        r.pack(fill="x", padx=px(14), pady=px(12))
        t = tk.Frame(r, bg=CARD)
        t.pack(side="left", fill="x", expand=True)
        label(t, pretty_var(k, with_group=False), F["semi"]).pack(anchor="w")
        label(t, ("Used by " + ", ".join(used)) if used else "Not used yet", F["small"], DIM, anchor="w",
              wraplength=px(360), justify="left").pack(anchor="w")
        val = dv[k]
        hi = max(100, int(val * 2.5 // 50 + 1) * 50)
        tick = label(r, "", F["small"], DIM, width=11, anchor="w")
        tick.pack(side="right")
        label(r, "ms", F["small"], DIM).pack(side="right", padx=(px(6), px(10)))
        ev = tk.StringVar(value=str(val))
        e = tk.Entry(r, textvariable=ev, width=6, bg=FIELD, fg=TEXT, insertbackground=TEXT, relief="flat",
                     font=F["semi"], justify="right", highlightthickness=1, highlightbackground=LINE,
                     highlightcolor=VIOLET, bd=0)
        e.pack(side="right", ipady=px(5))

        def show(v):
            tick.configure(text=f"≈ {v / TICK_MS:.1f} ticks")

        def from_slider(v, final):
            v = int(v)
            dv[k] = v
            ev.set(str(v))
            show(v)
            if final:
                self.store.save()

        sl = Slider(r, 0, hi, val, from_slider, width=px(320))
        sl.pack(side="right", padx=px(16))

        def from_entry(*_):
            try:
                v = max(0, int(float(ev.get())))
            except ValueError:
                return
            dv[k] = v
            sl.hi = max(sl.hi, v)
            sl.set(v)
            show(v)
            self.store.save()
        e.bind("<Return>", from_entry)
        e.bind("<FocusOut>", from_entry)
        show(val)

    def _add_var(self):
        def done(name):
            name = name.strip().lower().replace(" ", "_")
            if name and name not in self.store.data["delay_vars"]:
                self.store.data["delay_vars"][name] = 50
                self.store.save()
                self.go("timing")
        self.prompt("New timing variable", "Name (e.g. my_flick_delay_ms)", done, "Create")

    # ------------------------------------------------------------------ timing lab
    LAB_SOURCES = (("live", "Real macros"), ("bench", "Benchmark"), ("delivery", "Delivery"))
    LAB_HELP = {"live": "Every input your macros have sent since the app started: when it was due and when it was "
                        "really sent.",
                "bench": "300 waits of 2–30 ms on the playback engine. Nothing is sent.",
                "delivery": "How long Windows takes to pass an input on. Sends F24, which no keyboard has, and "
                            "catches it before any app sees it."}

    def page_lab(self):
        sc, body = self.new_scroll()
        bar = tk.Frame(body, bg=BG)
        bar.pack(fill="x", pady=(0, px(10)))
        Btn(bar, "Timing", ICONS["back"], lambda: self.go("timing"), "ghost", small=True).pack(side="left")
        head = self.header(body, "Timing lab", "How close every input lands to when it should.")
        Btn(head, "Export CSV…", None, self._lab_export).pack(side="right", anchor="s", padx=(px(8), 0))
        run = Btn(head, "Run benchmark", ICONS["play"], self._lab_run, "primary", width=px(170))
        fr = tk.Frame(body, bg=BG)
        fr.pack(fill="x")
        chips = {}
        for key, text in self.LAB_SOURCES:
            chips[key] = Btn(fr, text, variant="chip", small=True, command=lambda k=key: self._lab_pick(k))
            chips[key].pack(side="left", padx=(0, px(6)))
        Btn(fr, "Clear", None, self._lab_clear, "ghost", small=True).pack(side="right")
        note = label(body, "", F["small"], DIM, anchor="w", justify="left")
        note.pack(fill="x", pady=(px(10), px(12)))
        out = tk.Frame(body, bg=BG)
        out.pack(fill="x")
        self.lab_ui = {"run": run, "chips": chips, "note": note, "out": out, "sig": None, "next": 0}
        self._lab_tick()

    def _lab_events(self):
        src = self.lab["source"]
        return self.executor.timing.snapshot() if src == "live" else self.lab[src]

    def _lab_pick(self, src):
        self.lab["source"], self.lab["note"] = src, ""
        self.lab_ui["sig"] = None
        self._lab_tick()

    def _lab_clear(self):
        src = self.lab["source"]
        if src == "live":
            self.executor.timing.clear()
        else:
            self.lab[src] = []
        self.lab["note"], self.lab_ui["sig"] = "", None
        self._lab_tick()

    def _lab_tick(self):
        """Redraw when there is something new, at most twice a second."""
        ui, src = self.lab_ui, self.lab["source"]
        if not ui["out"].winfo_exists():
            return
        sig = (src, self.executor.timing.total if src == "live" else id(self.lab[src]), self.lab["busy"],
               self.lab["note"])
        if sig == ui["sig"] or (ui["sig"] and time.time() < ui["next"]):
            return
        ui["sig"], ui["next"] = sig, time.time() + 0.5
        for k, b in ui["chips"].items():
            b.set(active=k == src)
        if src == "live":
            ui["run"].pack_forget()
        else:
            ui["run"].set(text="Measuring…" if self.lab["busy"] else
                          "Run benchmark" if src == "bench" else "Measure delivery")
            ui["run"].pack(side="right", anchor="s")
        ui["note"].configure(text=self.lab["note"] or self.LAB_HELP[src], fg=WARN if self.lab["note"] else DIM)
        for w in ui["out"].winfo_children():
            w.destroy()
        ev = self._lab_events()
        if not ev:
            label(ui["out"], "No measurements yet", F["h2"]).pack(pady=(px(60), px(2)))
            label(ui["out"], "Run a macro and its timing shows up here." if src == "live" else
                  "Press the button above to start.", F["body"], DIM).pack()
            return
        errs = precision.errors_ms(ev)
        st = precision.summarize(errs)
        stats = tk.Frame(ui["out"], bg=CARD, highlightthickness=1, highlightbackground=LINE)
        stats.pack(fill="x")
        for n, (name, val, warn) in enumerate((
                ("Inputs", f"{st['count']:,}", False), ("Average", f"{st['avg']:.3f} ms", False),
                ("p50", f"{st['p50']:.3f} ms", False), ("p95", f"{st['p95']:.3f} ms", st["p95"] > 1),
                ("p99", f"{st['p99']:.3f} ms", st["p99"] > 2), ("Max", f"{st['worst']:.3f} ms", st["worst"] > 4),
                ("Within 1 ms", f"{int(st['within_1ms'] * 1000) / 10:g}%", st["within_1ms"] < 0.95))):
            stats.grid_columnconfigure(n, weight=1, uniform="s")
            c = tk.Frame(stats, bg=CARD)
            c.grid(row=0, column=n, sticky="w", padx=px(14), pady=px(12))
            label(c, name, F["small"], MUTED).pack(anchor="w")
            label(c, val, F["h2"], WARN if warn else TEXT).pack(anchor="w")
        label(ui["out"], "Delivery time" if src == "delivery" else "Timing error", F["caps"], MUTED).pack(
            anchor="w", pady=(px(18), px(8)))
        box = tk.Frame(ui["out"], bg=CARD, highlightthickness=1, highlightbackground=LINE)
        box.pack(fill="x")
        W.Histogram(box, [abs(e) for e in errs]).pack(fill="x", padx=px(14), pady=px(12))
        label(ui["out"], "Latest inputs", F["caps"], MUTED).pack(anchor="w", pady=(px(18), px(8)))
        box = tk.Frame(ui["out"], bg=CARD, highlightthickness=1, highlightbackground=LINE)
        box.pack(fill="x")
        cols = (("Macro", 3, "w"), ("Input", 3, "w"), ("Delivered after" if src == "delivery" else "Error", 2, "e"),
                ("Send call", 2, "e"))
        for n, (name, weight, side) in enumerate(cols):
            box.grid_columnconfigure(n, weight=weight, uniform="t")
            label(box, name, F["small"], DIM).grid(row=0, column=n, sticky=side, padx=px(14), pady=(px(8), px(4)))
        for r, e in enumerate(reversed(ev[-12:]), 1):
            err = (e.sent - e.due) / 1e6
            for n, (v, font, fg) in enumerate((
                    (e.macro, F["body"], TEXT), (e.what, F["body"], MUTED),
                    (f"{err:+.3f} ms", F["mono"], WARN if abs(err) > 2 else TEXT),
                    (f"{(e.done - e.sent) / 1e6:.3f} ms" if src == "live" else
                     f"{(e.done - e.due) / 1e6:.3f} ms" if src == "delivery" else "—", F["mono"], MUTED))):
                label(box, v, font, fg).grid(row=r, column=n, sticky=cols[n][2], padx=px(14),
                                             pady=(0, px(8 if r == min(12, len(ev)) else 2)))

    def _lab_run(self):
        if self.lab["busy"]:
            return
        src = self.lab["source"]
        self.lab.update(busy=True, note="")

        def done(ev):
            self.lab["busy"] = False
            if ev:
                self.lab[src] = ev
            else:
                self.lab["note"] = ("Windows didn't hand the test keys back. If an administrator window is in front, "
                                    "switch away from it and try again.")

        def work():
            ev = None
            try:
                ev = engine.loopback_check() if src == "delivery" else precision.benchmark()
            finally:
                self.events.put(("call", lambda: done(ev)))
        threading.Thread(target=work, daemon=True).start()

    def _lab_export(self):
        ev = self._lab_events()
        if not ev:
            return self.toast("Nothing to export yet", WARN)
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".csv", filetypes=[("CSV", "*.csv")],
                                            initialfile=f"overclutch-timing-{self.lab['source']}.csv")
        if path:
            try:
                precision.write_csv(path, ev)
                self.toast(f"Exported {len(ev)} rows", OK)
            except OSError as ex:
                self.toast(f"Couldn't save: {ex}", DANGER)

    # ------------------------------------------------------------------ activity page
    def page_activity(self):
        body = tk.Frame(self.main, bg=BG)
        body.pack(fill="both", expand=True, padx=px(38), pady=(px(30), px(30)))
        head = self.header(body, "Activity", "Live log of macro runs, tests, recordings and game switches.")
        Btn(head, "Clear", None, self._clear_log, small=True).pack(side="right", anchor="s")
        b = Box(body, fill="#0f1012", radius=16, pad=16)
        b.pack(fill="both", expand=True)
        self.log_box = tk.Text(b.inner, bg="#0f1012", fg=TEXT, relief="flat", font=F["mono"], bd=0, height=30,
                               wrap="word", highlightthickness=0, selectbackground=VIOLET, spacing1=px(3),
                               spacing3=px(3), cursor="arrow")
        self.log_box.pack(fill="both", expand=True)
        self.log_box.tag_configure("t", foreground=DIM)
        self.log_box.tag_configure("run", foreground="#d7d9dd")
        self.log_box.tag_configure("warn", foreground=WARN)
        self.log_box.tag_configure("prof", foreground="#8fd1b4")
        for ln in self.log_lines:
            self._log_insert(ln)
        self.log_box.configure(state="disabled")

    def _clear_log(self):
        self.log_lines = []
        if self.log_box is not None and self.log_box.winfo_exists():
            self.log_box.configure(state="normal")
            self.log_box.delete("1.0", "end")
            self.log_box.configure(state="disabled")

    def _log_insert(self, ln):
        t, msg = ln
        tag = "run" if msg.startswith(("Running", "Test", "Record")) else \
            "warn" if "paused" in msg or msg.startswith(("Blocked", "Stopped")) else \
            "prof" if msg.startswith("Now in") else ""
        self.log_box.insert("end", t + "   ", "t")
        self.log_box.insert("end", msg + "\n", tag)

    def log(self, msg):
        ln = (time.strftime("%H:%M:%S"), msg)
        self.log_lines = (self.log_lines + [ln])[-500:]
        if self.log_box is not None and self.log_box.winfo_exists():
            self.log_box.configure(state="normal")
            self._log_insert(ln)
            self.log_box.see("end")
            self.log_box.configure(state="disabled")

    # ------------------------------------------------------------------ settings page
    def page_settings(self):
        sc, body = self.new_scroll()
        self.header(body, "Settings", "Controls, behaviour and backups.")
        s = self.store.data["settings"]

        def section(title):
            label(body, title, F["caps"], MUTED).pack(anchor="w", pady=(px(14), px(8)))
            b = Box(body, fill=CARD, radius=16, pad=8)
            b.pack(fill="x")
            return b

        def row(b, title, sub, first=False):
            if not first:
                tk.Frame(b.inner, bg=LINE, height=1).pack(fill="x", padx=px(12))
            r = tk.Frame(b.inner, bg=CARD)
            r.pack(fill="x", padx=px(14), pady=px(12))
            t = tk.Frame(r, bg=CARD)
            t.pack(side="left", fill="x", expand=True)
            label(t, title, F["semi"]).pack(anchor="w")
            label(t, sub, F["small"], DIM, wraplength=px(520), justify="left").pack(anchor="w")
            return r

        b = section("Controls")
        r = row(b, "Master on/off key", "Press anytime (even in-game) to pause or resume all macros.", True)
        KeyButton(r, s.get("master_toggle_key", "f8"), self._set_master_key, self).pack(
            side="right")
        r = row(b, "Stop key", "Stops every running macro at once, even in the middle of a wait, and lets go of any "
                "keys it holds. Macros stay on. Can be a key, a controller button or a combo.")
        pk = s.get("panic_key") or []
        if pk:
            Btn(r, "Clear", None, lambda: (self._setting("panic_key", []), self.go("settings")), "ghost",
                small=True).pack(side="right", padx=(px(6), 0))
        Btn(r, "Change" if pk else "Choose", None, self._change_panic_key, small=True).pack(side="right",
                                                                                           padx=(px(10), 0))
        HotkeyChip(r, pk, "None").pack(side="right")
        r = row(b, "Record hotkey", "Start and stop recording from anywhere, including in-game. Inside a macro's "
                "editor it adds the steps to that macro.")
        Btn(r, "Change", None, self._change_record_hotkey, small=True).pack(side="right", padx=(px(10), 0))
        HotkeyChip(r, s.get("record_hotkey") or []).pack(side="right")
        r = row(b, "Sound cues", "A short rising chime when macros resume and a falling one when they pause.")
        Toggle(r, s.get("sound_cues", True), lambda v: self._setting("sound_cues", v)).pack(side="right")
        r = row(b, "Controller rumble", "One buzz when macros resume, two when they pause, so you know the master "
                "key worked without looking. Xbox-style controllers.")
        Toggle(r, s.get("rumble", True), lambda v: self._setting("rumble", v)).pack(side="right")

        b = section("Layers")
        r = row(b, "Layers", "Give your buttons a second set of macros. Pick a layer for each macro in its editor. "
                "A layer can use one button or two held together.", True)
        Btn(r, "Add layer", ICONS["add"], lambda: self.new_layer(), small=True).pack(side="right")
        for l in self._layers():
            tk.Frame(b.inner, bg=LINE, height=1).pack(fill="x", padx=px(12))
            r = tk.Frame(b.inner, bg=CARD)
            r.pack(fill="x", padx=px(14), pady=px(10))

            def rename(v, l=l):
                if v.strip() and v.strip() != l["name"]:
                    l["name"] = v.strip()
                    self.store.save()
            entry(r, l["name"], width=14, on_commit=rename, justify="left").pack(side="left", ipady=px(5))
            HotkeyChip(r, l["keys"]).pack(side="left", padx=(px(12), px(6)))
            Btn(r, "Change", None, lambda l=l: self._layer_rekey(l), "ghost", small=True).pack(side="left")
            Btn(r, "", ICONS["delete"], lambda l=l: self._layer_delete(l), "ghost", small=True).pack(side="right")
            Dropdown(r, l.get("mode", "hold"), list(logic.LAYER_MODES), lambda v, l=l: (
                l.update(mode=v), self.executor.latched.clear(), self.store.save()), width=150, small=True).pack(
                side="right", padx=px(8))
            Toggle(r, l.get("pass"), lambda v, l=l: (l.update({"pass": v}), self.store.save())).pack(side="right")
            tx = label(r, "Normal macros too", F["small"], MUTED, cursor="question_arrow")
            tx.pack(side="right", padx=px(8))
            W.Tooltip(tx, "Buttons with no macro on this layer use their normal one.")

        b = section("Window")
        r = row(b, "Keep running in the tray when closed", "Closing the window hides it to the system tray so "
                "macros keep working. Right-click the tray icon to quit.", True)
        Toggle(r, s.get("close_to_tray", True), lambda v: self._setting("close_to_tray", v)).pack(side="right")
        r = row(b, "Start with Windows", "Launch hidden in the tray when you sign in.")
        Toggle(r, traymod.get_startup(), self._startup).pack(side="right")

        b = section("Engine")

        def slider_row(key, title, sub, lo, hi, fmt, scale=1, first=False):
            r = row(b, title, sub, first)
            val = s.get(key, lo)
            vl = label(r, fmt(val), F["semi"], TEXT, width=8, anchor="e")
            vl.pack(side="right")

            def ch(v, final):
                v = v / scale if scale != 1 else int(v)
                vl.configure(text=fmt(v))
                s[key] = round(v, 2) if scale != 1 else v
                if final:
                    self.store.save()
            Slider(r, lo * scale, hi * scale, val * scale, ch, width=px(300)).pack(side="right", padx=px(16))

        slider_row("stage2_window_ms", "Second-press window", "For 2-stage macros: how long after stage 1 a second "
                   "press still triggers stage 2. Default is 100 ms.", 0, 400, lambda v: f"{int(v)} ms",
                   first=True)
        slider_row("hold_threshold_ms", "Tap / hold time", "For buttons with an “on tap” and an “on hold” "
                   "macro: let go sooner than this = tap, keep holding = hold. Shorter feels snappier but makes "
                   "accidental holds likelier.", 120, 400, lambda v: f"{int(v)} ms")
        slider_row("double_tap_ms", "Double-tap time", "How soon a second press must follow for “on double tap” "
                   "macros.", 120, 600, lambda v: f"{int(v)} ms")
        slider_row("humanize_variance_percent", "Humanize variance", "Random ± variation applied to waits on macros "
                   "with Humanize timing turned on.", 0, 30, lambda v: f"±{int(v)}%")
        slider_row("stick_deadzone", "Stick deadzone", "How far the left stick must be pushed for 'Both' macros to "
                   "pick left instead of right.", 0.05, 0.9, lambda v: f"{v:.2f}", scale=100)

        b = section("Accessibility")
        slider_row("debounce_ms", "Ignore shaky presses", "Skips a press that follows a release of the same button "
                   "this quickly. Helps with tremor or worn buttons. The stop key is never skipped.", 0, 300,
                   lambda v: f"{int(v)} ms" if v else "Off", first=True)
        r = row(b, "One-handed controller", "Adds a layer on a stick click (press it, then one button) and four "
                "starter macros for that hand, switched off so you can edit them.")
        Btn(r, "Right hand", None, lambda: self._one_hand("right"), small=True).pack(side="right")
        Btn(r, "Left hand", None, lambda: self._one_hand("left"), small=True).pack(side="right", padx=px(8))
        row(b, "Hold without holding", "Set a macro's type to “Hold until pressed again”: one press holds its keys, "
            "the next lets go.")

        b = section("More pages and control")
        self.api_rows(row, b)
        for key, t, sub in (("practice", "Practice page", "Train your own timing. Sends nothing."),
                            ("desktop", "Desktop page", "Text shortcuts, window layouts and clipboard history.")):
            r = row(b, t, sub)
            Toggle(r, s.get("show_" + key, True), lambda v, key=key: (self._setting("show_" + key, v),
                                                                     self.show_nav())).pack(side="right")

        b = section("Extras")
        self.extras_rows(row, b)

        b = section("Updates")
        r = row(b, f"{APP_NAME} {APP_VERSION}", "New versions are published on GitHub and install with one click. "
                "Your macros and settings are kept.", True)
        Btn(r, "Check now", None, lambda: self.check_for_updates(manual=True), small=True).pack(side="right")
        Btn(r, "Release notes", None, lambda: os.startfile(updater.RELEASES_PAGE), "ghost", small=True).pack(
            side="right", padx=px(8))
        r = row(b, "Check for updates on startup", "Looks for a newer version a few seconds after the app opens.")
        Toggle(r, s.get("check_updates", True), lambda v: self._setting("check_updates", v)).pack(side="right")

        b = section("Backups")
        r = row(b, "Automatic backups", f"Saved on every start and before deletes, imports and restores. The newest "
                f"{MAX_BACKUPS} are kept.", True)
        Btn(r, "Open folder", None, lambda: os.startfile(BACKUP_DIR), small=True).pack(side="right")
        Btn(r, "Back up now", None, lambda: (self.store.backup("manual"), self.go("settings"),
                                             self.toast("Backup saved", OK)), small=True).pack(side="right",
                                                                                               padx=px(8))
        for path in self.store.backups()[:8]:
            base = os.path.basename(path)[:-5]
            ts, _, reason = base.partition("_")
            try:
                when = time.strftime("%b %d, %H:%M:%S", time.strptime(ts, "%Y%m%d-%H%M%S"))
            except ValueError:
                when = ts
            r2 = tk.Frame(b.inner, bg=CARD)
            r2.pack(fill="x", padx=px(14), pady=px(2))
            label(r2, when, F["mono"], MUTED).pack(side="left")
            label(r2, "   " + reason.replace("-", " "), F["small"], DIM).pack(side="left")
            Btn(r2, "Restore", None, lambda p=path, w=when: self._restore_backup(p, w), "ghost", small=True).pack(
                side="right")
        tk.Frame(b.inner, bg=CARD, height=px(6)).pack()
        r = row(b, "Restore the default macro library", "Replace everything with the macros Overclutch ships with.")
        Btn(r, "Restore originals", None, self._restore, "danger", small=True).pack(side="right")

        label(body, "Activity", F["caps"], MUTED).pack(anchor="w", pady=(px(14), px(8)))
        b = Box(body, fill=CARD, radius=6, pad=12)
        b.pack(fill="x")
        hr = tk.Frame(b.inner, bg=CARD)
        hr.pack(fill="x", pady=(0, px(8)))
        label(hr, "Macro runs, tests, recordings and game switches since the app started.", F["small"], DIM).pack(
            side="left")
        Btn(hr, "Clear", None, self._clear_log, "ghost", small=True).pack(side="right")
        self.log_box = tk.Text(b.inner, bg=CARD, fg=TEXT, relief="flat", font=F["mono"], bd=0, height=12,
                               wrap="word", highlightthickness=0, selectbackground=W.ACCENT_LINE, spacing1=px(2),
                               spacing3=px(2), cursor="arrow")
        self.log_box.pack(fill="x")
        self.log_box.tag_configure("t", foreground=DIM)
        self.log_box.tag_configure("run", foreground="#d7d9dd")
        self.log_box.tag_configure("warn", foreground=WARN)
        self.log_box.tag_configure("prof", foreground="#8fd1b4")
        for ln in self.log_lines:
            self._log_insert(ln)
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _setting(self, k, v):
        self.store.data["settings"][k] = v
        self.store.save()
        self.toast("Saved", OK)

    def _startup(self, v):
        try:
            traymod.set_startup(v, None if getattr(sys, "frozen", False) else os.path.abspath(__file__))
            self.toast("Will start with Windows" if v else "Won't start with Windows", OK)
        except OSError as ex:
            self.toast(f"Couldn't change startup: {ex}", DANGER)

    def _change_record_hotkey(self):
        self.capture_combo("Record hotkey", "Hold the key combination you want (keyboard only).",
                           lambda hk: (self._setting("record_hotkey", hk), self.go("settings")),
                           keyboard_only=True)

    def _set_master_key(self, v):
        s = self.store.data["settings"]
        self._setting("master_toggle_key", v)
        if s.get("panic_key") == [v]:       # one key can't be both: move the stop key to a free one
            s["panic_key"] = default_panic_key(self.store.data)
            self.store.save()
            self.go("settings")

    def _change_panic_key(self):
        def save(hk):
            if hk == [self.store.data["settings"].get("master_toggle_key")]:
                return self.toast("That's already your master on/off key", WARN)
            self._setting("panic_key", hk)
            self.go("settings")
        self.capture_combo("Stop key", "Press the key, controller button or combo that should stop every running "
                           "macro. Pick something you don't use in game.", save)

    def _restore_backup(self, path, when):
        def yes():
            self.store.backup("before-restore")
            self.store.load_from(path)
            self.go("settings")
            self.toast(f"Restored backup from {when}", OK)
        self.confirm("Restore this backup?", f"Your library goes back to how it was on {when}. Your current state is "
                     "backed up first.", "Restore", yes)

    def _restore(self):
        def yes():
            self.store.backup("before-restore")
            self.store.load_from(os.path.join(HERE, "default_data.json"))
            self.go("settings")
            self.toast("Restored default library", OK)
        self.confirm("Restore default macros?", "This replaces your library, bindings and timing with the defaults "
                     "Overclutch ships with. Your current state is backed up first.", "Restore", yes)

    # ------------------------------------------------------------------ modals
    def _modal(self, w=460):
        top = tk.Toplevel(self, bg="#17181b")
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        # No top.transient(self): on Windows a borderless (overrideredirect) window that is also transient gets
        # placed *behind* the main window, so the modal was invisible while its grab blocked every click.
        top.minsize(px(w), 1)
        f = tk.Frame(top, bg="#17181b", highlightthickness=1, highlightbackground=LINE_HI)
        f.pack(fill="both", expand=True)
        inner = tk.Frame(f, bg="#17181b")
        inner.pack(fill="both", expand=True, padx=px(26), pady=px(24))

        def place():
            if not top.winfo_exists():
                return
            top.update_idletasks()
            ww, hh = max(px(w), top.winfo_reqwidth()), top.winfo_reqheight()
            x = self.winfo_rootx() + (self.winfo_width() - ww) // 2
            y = self.winfo_rooty() + (self.winfo_height() - hh) // 2
            top.geometry(f"+{x}+{y}")   # position only: the size follows the content (e.g. hotkey chips appearing)
            top.lift()
            top.focus_force()
        top.after(1, place)
        top.grab_set()
        top.bind("<Escape>", lambda e: top.destroy())
        top.focus_force()
        return top, inner

    def confirm(self, title, text, ok_text, on_ok):
        top, i = self._modal()
        label(i, title, F["h2"]).pack(anchor="w")
        label(i, text, F["body"], MUTED, wraplength=px(400), justify="left").pack(anchor="w", pady=(px(6), px(20)))
        r = tk.Frame(i, bg="#17181b")
        r.pack(fill="x")
        Btn(r, ok_text, None, lambda: (top.destroy(), on_ok()), "primary").pack(side="right")
        Btn(r, "Cancel", None, top.destroy, "ghost").pack(side="right", padx=px(8))

    def prompt(self, title, text, on_ok, ok_text="OK"):
        top, i = self._modal()
        label(i, title, F["h2"]).pack(anchor="w")
        label(i, text, F["body"], MUTED).pack(anchor="w", pady=(px(6), px(12)))
        e = entry(i, "", width=30, justify="left")
        e.pack(fill="x", ipady=px(7))
        e.focus_set()
        r = tk.Frame(i, bg="#17181b")
        r.pack(fill="x", pady=(px(18), 0))
        ok = lambda: (top.destroy(), on_ok(e.get()))
        e.bind("<Return>", lambda ev: ok())
        Btn(r, ok_text, None, ok, "primary").pack(side="right")
        Btn(r, "Cancel", None, top.destroy, "ghost").pack(side="right", padx=px(8))

    def capture_hotkey(self, m):
        def save(hk):
            ls = [l for l in self._layers() if set(l["keys"]) <= set(hk)]
            if ls:
                l = max(ls, key=lambda l: len(l["keys"]))
                rest = [h for h in hk if h not in l["keys"]]
                if not rest:
                    return self.toast(f"That switches to layer {l['name']}. Hold it with another button", WARN)
                if l.get("mode", "hold") == "hold":      # holding a layer button while assigning = put it there
                    m["layer"], hk = l["id"], rest
            self._set_hotkey(m, hk)
            self.toast("Hotkey set: " + " + ".join(hotkey_text(h) for h in self._shown_hotkey(m)), OK)
        self.capture_combo("Assign hotkey", f"Press a controller button, key, or mouse button (middle, 4, 5) for "
                           f"“{m['name']}”. Hold up to three for a combo.", save)

    def capture_combo(self, title, sub, on_save, keyboard_only=False, max_keys=3):
        top, i = self._modal(520)
        label(i, title, F["h2"]).pack()
        label(i, sub, F["body"], MUTED, wraplength=px(440), justify="center").pack(pady=(px(4), px(16)))
        pad = None
        if not keyboard_only:
            pad = ControllerView(i, width=px(340))
            pad.pack()
            self.live_pads.append(pad)
        res = tk.Frame(i, bg="#17181b", height=px(40))
        res.pack(pady=(px(14), 0))
        chip_holder = [None]
        got = []
        state = {"last": 0}
        r = tk.Frame(i, bg="#17181b")
        r.pack(fill="x", pady=(px(18), 0))

        def close():
            self.capture = None
            self.executor.capturing = False
            if pad in self.live_pads:
                self.live_pads.remove(pad)
            top.destroy()

        def save():
            if got:
                close()
                on_save(list(got))

        def close_flags():          # the modal went away some other way: never leave capture switched on
            if self.capture is on_press:
                self.capture = None
            self.executor.capturing = False

        Btn(r, "Save", None, save, "primary").pack(side="right")
        Btn(r, "Cancel", None, close, "ghost").pack(side="right", padx=px(8))
        label(r, "Esc cancels", F["small"], DIM).pack(side="left")

        def on_press(name):
            if name == "esc":
                return close()
            if name in ("mouse_left", "mouse_right"):
                return
            if keyboard_only and (name.startswith("gamepad_") or name.startswith("mouse")):
                return
            now = time.time()
            if now - state["last"] > 0.6 and not any(self.inputs.is_held(g) for g in got):
                got.clear()
            state["last"] = now
            if name not in got and len(got) < max_keys:
                got.append(name)
            if chip_holder[0]:
                chip_holder[0].destroy()
            chip_holder[0] = HotkeyChip(res, got)
            chip_holder[0].pack()
        self.capture = on_press
        self.executor.capturing = True
        top.bind("<Destroy>", lambda e: e.widget is top and close_flags())
        top.protocol("WM_DELETE_WINDOW", close)
        top.bind("<Escape>", lambda e: close())

    def toast(self, msg, color=OK):
        if self.state() == "withdrawn":
            return
        t = tk.Toplevel(self, bg="#1d1f23")
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        t.attributes("-alpha", 0.0)
        f = tk.Frame(t, bg="#1d1f23", highlightthickness=1, highlightbackground=LINE_HI)
        f.pack()
        d = tk.Canvas(f, width=px(10), height=px(10), bg="#1d1f23", highlightthickness=0)
        d.create_oval(0, 0, px(10), px(10), fill=color, outline="")
        d.pack(side="left", padx=(px(14), px(8)), pady=px(12))
        label(f, msg, F["semi"]).pack(side="left", padx=(0, px(16)))
        t.update_idletasks()
        x = self.winfo_rootx() + self.winfo_width() - t.winfo_reqwidth() - px(24)
        y = self.winfo_rooty() + self.winfo_height() - t.winfo_reqheight() - px(24)
        old = getattr(self, "_toast", None)
        if old and old.winfo_exists():
            old.destroy()
        self._toast = t
        t.geometry(f"+{x}+{y}")

        def fade(a, d):
            if not t.winfo_exists():
                return
            a += d
            if a <= 0:
                return t.destroy()
            t.attributes("-alpha", min(a, 0.97))
            if (d > 0 and a < 0.97) or d < 0:      # keep stepping: fade in to full, or fade out until gone
                t.after(15, fade, a, d)
        fade(0, 0.12)
        t.after(2200, lambda: fade(0.97, -0.08))
        t.after(4000, lambda: t.winfo_exists() and t.destroy())   # safety net: never leave a toast behind

    # ------------------------------------------------------------------ tray / sound / input plumbing
    def _tray_menu(self):
        return [("open", "Open " + APP_NAME),
                ("stop", "Stop running macros"),
                ("toggle", "Pause macros" if self.executor.enabled else "Resume macros"),
                ("sep", None), ("quit", "Quit")]

    def _tray_cmd(self, c):
        if c == "open":
            self.deiconify()
            self.lift()
            self.focus_force()
        elif c == "stop":
            self.executor.panic()
        elif c == "toggle":
            self.executor.set_enabled(not self.executor.enabled)
        elif c == "quit":
            self._quit()

    def _warn_blocked(self, exe):
        """The active window has administrator rights: Windows silently drops what we send. Say so once per app."""
        exe = exe or "This window"
        if exe in self._blocked_warned:
            return
        self._blocked_warned.add(exe)
        text = (f"{exe} is running as administrator, so Windows blocks input from {APP_NAME}. Start {exe} normally, "
                f"or run {APP_NAME} as administrator if you trust it.")
        self.log("Blocked: " + text)
        try:
            self.tray.notify("Macros can't reach this window", text)
        except Exception:
            pass

    def _chime(self, on):
        if self.store.data["settings"].get("rumble", True):
            self.inputs.rumble([(0.55, 90, 0)] if on else [(0.35, 60, 70), (0.35, 60, 0)])
        if not self.store.data["settings"].get("sound_cues", True):
            return
        notes = (660, 990) if on else (990, 560)
        threading.Thread(target=lambda: [winsound.Beep(n, 70) for n in notes], daemon=True).start()

    def _keypress(self, e):
        if self.key_capture:
            if e.keysym == "Escape":
                self.key_capture(None)
            else:
                n = tk_key_name(e)
                if n:
                    self.key_capture(n)
            return "break"

    def _mousepress(self, e):
        if self.key_capture and getattr(self, "_kc_armed", False):
            n = {1: "mouse_left", 2: "mouse_middle", 3: "mouse_right"}.get(e.num)
            if n:
                self.key_capture(n)
                return "break"

    def _live(self):
        if getattr(self, "_quitting", False):
            return
        try:
            while True:
                kind, val = self.events.get_nowait()
                if kind == "press" and self.capture:
                    self.capture(val)
                elif kind == "log":
                    self.log(val)
                elif kind == "toggled":
                    self._chime(val)
                elif kind == "panic":
                    self.toast(f"Stopped {val} macro{'s' if val > 1 else ''}", WARN)
                    if self.store.data["settings"].get("sound_cues", True):
                        threading.Thread(target=lambda: winsound.Beep(440, 120), daemon=True).start()
                elif kind == "blocked":
                    self._warn_blocked(val)
                elif kind == "call":
                    val()
                elif kind == "update":
                    self._got_update(*val)
                elif kind == "update_progress":
                    if getattr(self, "_upd_label", None) and self._upd_label.winfo_exists():
                        self._upd_label.configure(text=f"Downloading… {int(val * 100)}%")
                elif kind == "update_ready":
                    self._install_update(val)
                elif kind == "update_failed":
                    self._update_failed(val)
                elif kind == "tray":
                    self._tray_cmd(val)
                    if getattr(self, "_quitting", False):   # "Quit" from the tray destroyed the window
                        return
        except queue.Empty:
            pass
        held = self.inputs.held
        rk = self.store.data["settings"].get("record_hotkey") or []
        down = bool(rk) and all(k in held for k in rk)
        if down and not self._rec_hk_down and not self.capture:
            if self.rec:
                self.stop_recording(via_hotkey=True)
            else:
                self.start_recording(self.editing if self.view == "editor" and self.editing and
                                     self.editing["type"] not in ("conditional", "flow", "script") else None)
        self._rec_hk_down = down
        if self.rec and self.rec_pill:
            self.rec_pill.tick(time.time() - self.rec["t0"])

        pad = self.inputs.controller
        on = self.executor.enabled
        act = engine.active_now(self.store.data, self.inputs)
        game_names = [p["name"] for p in self.profiles() if p["id"] in act and logic.scope_rank(p)]
        layers_on = [l["name"] for l in self.executor.active_layers()]
        st = (pad, self.inputs.controller_kind, on, tuple(game_names), tuple(layers_on))
        if getattr(self, "_last_st", None) != st:
            prev = getattr(self, "_last_st", None)
            if prev and prev[3] != st[3] and game_names:
                self.log("Now in " + ", ".join(game_names) + " — its macros are live")
            self._last_st = st
            self.pad_text.configure(text=f"{self.inputs.controller_label()} connected" if pad is not None
                                    else "No controller found")
            self.prof_text.configure(text=(("Live: " + ", ".join(game_names)) if game_names else "Live: Global only") +
                                     (f"  ·  {layers_on[0]}" if layers_on else ""),
                                     fg="#8fd1b4" if game_names else MUTED)
            self.master_tg.set(on)
            key = self.store.data["settings"].get("master_toggle_key", "f8").upper()
            self.master_title.configure(text="Macros active" if on else "Macros paused", fg=TEXT if on else MUTED)
            self.master_sub.configure(text=f"Press {key} to toggle")
            try:
                self.tray.set_tip(APP_NAME + " — " + ("active" if on else "paused"))
            except Exception:
                pass
        blk = self.inputs.fg_exe if self.inputs.fg_blocked else None
        if blk != getattr(self, "_last_blk", None):
            self._last_blk = blk
            if blk:
                self.block_text.configure(text=f"{blk} runs as administrator, so macros and keyboard hotkeys can't "
                                               "reach it")
                self.block_text.pack(anchor="w", fill="x", pady=(px(8), 0), after=self.prof_text.master)
                if game_names:
                    self._warn_blocked(blk)
            else:
                self.block_text.pack_forget()
                self.executor.recover_lost()
        if self.lab_ui:
            self._lab_tick()
        self.phase2_tick()
        now = time.time()
        if pad is not None:     # slow "breathing" dot while a controller is connected
            self.pad_dot.itemconfigure(self.pad_oval, fill=mix(OK, "#1f4d38", (math.sin(now * 2.4) + 1) / 4))
        else:
            self.pad_dot.itemconfigure(self.pad_oval, fill=WARN)
        new = {h for h in held - self._prev_held if h.startswith("gamepad_")}
        self._prev_held = set(held)
        if new:
            self.press_text.configure(text=hotkey_text(sorted(new)[0]))
            self._press_t = now
        fade = min(1.0, max(0.0, (now - self._press_t - 0.6) / 0.6))
        self.press_text.configure(fg=mix(W.ACCENT, CARD, fade))
        for p in list(self.live_pads):
            if p.winfo_exists():
                p.update_state(held, self.inputs.stick_x, pad is not None)
        for c in self.live_chips:
            if c.winfo_exists():
                c.set_held(held)
        active = self.executor.active
        for mid, c in self.cards.items():
            b = c["box"]
            if not b.winfo_exists():
                continue
            if c.get("kind") == "row":
                self._animate_row(c, mid in active)
                continue
            if mid in active:
                b.set_outline(W.grad_at((math.sin(time.time() * 4) + 1) / 2), 2)
            elif c["hover"]:
                b.set_outline(LINE_HI, 1)
            else:
                b.set_outline(LINE, 1)
        if self.view == "editor" and self.editing is not None and getattr(self, "test_btn", None) and \
                self.test_btn.winfo_exists():
            want = "Stop" if self.editing["id"] in active else "Test in 3s"
            if self.test_btn.text != want:
                self.test_btn.set(text=want, icon=ICONS["stop" if want == "Stop" else "play"])
        if self.stick_meter is not None:
            self._draw_stick(self.inputs.stick_x)
        self.after(33, self._live)

    # ------------------------------------------------------------------ updates
    def check_for_updates(self, manual=False):
        def work():
            try:
                self.events.put(("update", (updater.check(APP_VERSION), manual, None)))
            except Exception as ex:
                self.events.put(("update", (None, manual, str(ex))))
        threading.Thread(target=work, daemon=True).start()
        if manual:
            self.toast("Checking for updates…", VIOLET)

    def _got_update(self, info, manual, error):
        if error:
            if manual:
                self.toast("Couldn't check for updates — are you online?", WARN)
            return
        if not info:
            if manual:
                self.toast(f"You're on the latest version ({APP_VERSION})", OK)
            return
        self.update_info = info
        self._show_update_card()
        if self.state() == "withdrawn":
            self.tray.notify(f"{APP_NAME} {info['version']} is available", "Open the app to update.")
        if manual:
            self.start_update()

    def _show_update_card(self):
        for w in self.update_slot.winfo_children():
            w.destroy()
        info = self.update_info
        if not info:
            return
        b = Box(self.update_slot, fill=CARD, radius=6, pad=14, outline=W.ACCENT_LINE)
        b.pack(fill="x", pady=(0, px(10)))
        label(b.inner, f"Update available · {info['version']}", F["semi"]).pack(anchor="w")
        label(b.inner, f"You have {APP_VERSION}", F["small"], MUTED).pack(anchor="w", pady=(0, px(8)))
        Btn(b.inner, "Update now", None, self.start_update, "primary", small=True).pack(anchor="w")

    def start_update(self):
        info = self.update_info
        if not info:
            return
        if not updater.is_frozen() or not info.get("exe_url"):
            os.startfile(info.get("page") or updater.RELEASES_PAGE)
            return
        top, i = self._modal(480)
        label(i, f"Update to {APP_NAME} {info['version']}?", F["h2"]).pack(anchor="w")
        notes = info.get("notes") or "Bug fixes and improvements."
        if len(notes) > 600:
            notes = notes[:600].rstrip() + "…"
        label(i, notes, F["body"], MUTED, wraplength=px(420), justify="left").pack(anchor="w", pady=(px(8), px(4)))
        label(i, "Your macros and settings are kept. The app restarts when it's done.", F["small"], DIM).pack(
            anchor="w", pady=(px(4), px(16)))
        self._upd_label = label(i, "", F["small"], VIOLET)
        self._upd_label.pack(anchor="w")
        r = tk.Frame(i, bg="#17181b")
        r.pack(fill="x", pady=(px(14), 0))

        def go():
            go_btn.set(text="Downloading…")
            go_btn.command = None
            self._upd_label.configure(text="Downloading…")

            def work():
                try:
                    path = updater.download(info, lambda f: self.events.put(("update_progress", f)))
                    self.events.put(("update_ready", path))
                except Exception as ex:
                    self.events.put(("update_failed", str(ex)))
            threading.Thread(target=work, daemon=True).start()
        go_btn = Btn(r, "Update now", None, go, "primary")
        go_btn.pack(side="right")
        Btn(r, "Later", None, top.destroy, "ghost").pack(side="right", padx=px(8))
        self._upd_top = top

    def _install_update(self, path):
        try:
            self.store.save()
            updater.apply_and_restart(path)
        except Exception as ex:
            return self._update_failed(f"Couldn't install the update: {ex}")
        self._quit()

    def _update_failed(self, msg):
        log_error("update", msg)
        top = getattr(self, "_upd_top", None)
        if top and top.winfo_exists():
            top.destroy()
        self.confirm("Update failed", msg + "\n\nYou can also download it yourself from the releases page.",
                     "Open releases page", lambda: os.startfile(updater.RELEASES_PAGE))

    def report_callback_exception(self, exc, val, tb):
        if getattr(self, "_quitting", False):     # leftovers firing while the app shuts down
            return
        log_error("ui", "".join(traceback.format_exception(exc, val, tb)))
        now = time.time()
        if now - getattr(self, "_last_err_toast", 0) > 5:
            self._last_err_toast = now
            try:
                self.toast("Something went wrong — details saved to crash.log", DANGER)
            except Exception:
                pass

    def _close(self):
        s = self.store.data["settings"]
        self._prac_stop()
        self.store.save()
        if s.get("close_to_tray", True):
            self.withdraw()
            old = getattr(self, "_toast", None)       # don't leave a toast floating over the desktop
            if old and old.winfo_exists():
                old.destroy()
            if not s.get("tray_hint_shown"):
                s["tray_hint_shown"] = True
                self.store.save()
                self.tray.notify("Still running", "Macros keep working. Right-click the tray icon to quit.")
            return
        self._quit()

    def _quit(self):
        if getattr(self, "_quitting", False):
            return
        self._quitting = True
        self.phase2_stop()
        self.phase3_stop()
        self.executor.stop_all()
        self.store.save()
        try:
            self.tray.remove()
        except Exception:
            pass
        self.destroy()


class NavItem(tk.Canvas):
    """Sidebar entry. The accent bar grows in when it becomes active and the background fades on hover."""

    def __init__(self, parent, text, icon, command):
        super().__init__(parent, height=px(36), bg=SIDEBAR, highlightthickness=0, cursor="hand2")
        self.text, self.icon, self.command = text, icon, command
        self.active = self.hover = False
        self.grow, self.glow = 0.0, 0.0
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Enter>", lambda e: self._h(True))
        self.bind("<Leave>", lambda e: self._h(False))
        self.bind("<Button-1>", lambda e: command())

    def _h(self, v):
        self.hover = v
        start = self.glow
        W.tween(self, 4, lambda t: (setattr(self, "glow", start + ((1.0 if v else 0.0) - start) * t), self.draw()))

    def set_active(self, v):
        was, self.active = self.active, v
        if v and not was:
            W.tween(self, 7, lambda t: (setattr(self, "grow", 1 - (1 - t) ** 3), self.draw()))
        else:
            self.grow = 1.0 if v else 0.0
            self.draw()

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if self.active:
            rrect(self, 0, 0, w, h, px(5), fill=CARD_HI, outline="")
            half = (h / 2 - px(10)) * self.grow
            self.create_rectangle(0, h / 2 - half, px(3), h / 2 + half, fill=W.ACCENT, outline="")
        elif self.glow > 0.02:
            rrect(self, 0, 0, w, h, px(5), fill=mix(SIDEBAR, "#1a1b1e", self.glow), outline="")
        fg = TEXT if self.active else mix(MUTED, TEXT, self.glow)
        self.create_text(px(20), h / 2 + 1, text=self.icon, fill=W.ACCENT if self.active else fg, font=F["icon"])
        self.create_text(px(44), h / 2, text=self.text, fill=fg, font=F["semi"], anchor="w")


class KeyButton(tk.Canvas):
    """Keycap that captures the next key / mouse button when clicked."""

    def __init__(self, parent, value, command, app):
        self.h = px(38)
        super().__init__(parent, width=px(150), height=self.h + px(3), bg=bg_of(parent), highlightthickness=0,
                         cursor="hand2")
        self.value, self.command, self.app = value, command, app
        self.listening = self.hover = False
        self.bind("<Enter>", lambda e: self._h(True))
        self.bind("<Leave>", lambda e: self._h(False))
        self.bind("<ButtonRelease-1>", self._start)
        self.draw()

    def _h(self, v):
        self.hover = v
        self.draw()

    def _start(self, e=None):
        if self.listening or self.app.key_capture:
            return
        self.listening = True
        self.app.key_capture = self._got
        self.app.executor.capturing = True
        self.app._kc_armed = False
        self.after(250, lambda: setattr(self.app, "_kc_armed", True))
        self.draw()

    def _got(self, v):
        self.listening = False
        self.app.key_capture = None
        self.app.executor.capturing = False
        self.app._kc_armed = False
        if v and v != self.value:
            self.value = v
            self.command(v)
        if self.winfo_exists():
            self.draw()

    def draw(self):
        self.delete("all")
        w, h = int(self.cget("width")), self.h
        if self.listening:
            grad_rrect(self, 0, 0, w, h, px(10))
            self.create_text(w / 2, h / 2, text="Press a key…", fill="#fff", font=F["semi"])
            return
        rrect(self, 0, px(3), w, h + px(3), px(10), fill="#0a0a0f", outline="")
        rrect(self, 0, 0, w, h, px(10), fill="#26282d" if self.hover else "#1d1f23",
              outline=VIOLET if self.hover else LINE_HI)
        txt = pretty(self.value) if len(self.value) > 1 else self.value.upper()
        self.create_text(w / 2, h / 2, text=txt, fill=TEXT, font=F["semi"])


class CountDown:
    """Floating round countdown overlay, then runs `done`."""

    def __init__(self, app, secs, done):
        self.app, self.done, self.secs = app, done, secs
        self.t0 = time.time()
        size = px(200)
        t = self.top = tk.Toplevel(app)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        t.configure(bg="#010101")
        t.attributes("-transparentcolor", "#010101")
        x = app.winfo_rootx() + (app.winfo_width() - size) // 2
        y = app.winfo_rooty() + (app.winfo_height() - size) // 2
        t.geometry(f"{size}x{size}+{x}+{y}")
        self.c = tk.Canvas(t, width=size, height=size, bg="#010101", highlightthickness=0)
        self.c.pack()
        self.size = size
        self.tick()

    def tick(self):
        el = time.time() - self.t0
        if el >= self.secs:
            self.top.destroy()
            self.done()
            return
        c, s = self.c, self.size
        c.delete("all")
        c.create_oval(px(6), px(6), s - px(6), s - px(6), fill="#17181b", outline="#2b2d32", width=px(8))
        frac = el / self.secs
        c.create_arc(px(6), px(6), s - px(6), s - px(6), start=90, extent=-359.9 * (1 - frac), style="arc",
                     outline=W.grad_at(frac), width=px(8))
        c.create_text(s / 2, s / 2 - px(8), text=str(int(self.secs - el) + 1), fill=TEXT, font=F["big"])
        c.create_text(s / 2, s / 2 + px(36), text="switch to the game", fill=MUTED, font=F["small"])
        self.top.after(30, self.tick)


class RecordPill:
    """Small always-on-top recording indicator at the top of the screen."""

    def __init__(self, app, on_stop):
        t = self.top = tk.Toplevel(app)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        t.configure(bg="#010101")
        t.attributes("-transparentcolor", "#010101")
        w, h = px(440), px(52)
        sw = app.winfo_screenwidth()
        t.geometry(f"{w}x{h}+{(sw - w) // 2}+{px(18)}")
        c = self.c = tk.Canvas(t, width=w, height=h, bg="#010101", highlightthickness=0)
        c.pack()
        rrect(c, 1, 1, w - 1, h - 1, h / 2, fill="#1a1b1e", outline="#3a2a3a")
        self.dot = c.create_oval(px(18), h / 2 - px(6), px(30), h / 2 + px(6), fill="#ef4444", outline="")
        self.txt = c.create_text(px(42), h / 2, text="Recording  0.0 s", fill=TEXT, font=F["semi"], anchor="w")
        hk = " + ".join(x.upper() if len(x) == 1 else x.capitalize()
                        for x in app.store.data["settings"].get("record_hotkey") or [])
        c.create_text(px(180), h / 2, text=f"{hk} to stop", fill=DIM, font=F["small"], anchor="w")
        bx = w - px(84)
        rrect(c, bx, px(10), w - px(12), h - px(10), px(10), fill="#3a1620", outline="#6b2a3a", tags="stop")
        c.create_text((bx + w - px(12)) / 2, h / 2, text="Stop", fill="#fecdd3", font=F["semi"], tags="stop")
        c.tag_bind("stop", "<ButtonRelease-1>", lambda e: on_stop())

    def tick(self, el):
        if not self.top.winfo_exists():
            return
        self.c.itemconfigure(self.txt, text=f"Recording  {el:.1f} s")
        self.c.itemconfigure(self.dot, fill="#ef4444" if int(el * 2) % 2 == 0 else "#7f1d1d")


_instance_mutex = None


def acquire_single_instance(wait_s=0.0):
    """True if this is the only running copy. While an update restarts the app the old copy may still be
    closing, so the new one can wait for it."""
    global _instance_mutex
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    end = time.time() + wait_s
    while True:
        h = k32.CreateMutexW(None, False, "Local\\Overclutch.SingleInstance")
        if ctypes.get_last_error() != 183:          # ERROR_ALREADY_EXISTS
            _instance_mutex = h
            return True
        k32.CloseHandle(ctypes.c_void_p(h))
        if time.time() >= end:
            return False
        time.sleep(0.25)


def show_running_copy():
    """Ask the copy that's already running to open its window (same message as clicking its tray icon)."""
    u32 = ctypes.windll.user32
    u32.FindWindowW.restype = ctypes.c_void_p
    hwnd = u32.FindWindowW("OverclutchTray", None)
    if hwnd:
        u32.PostMessageW(ctypes.c_void_p(hwnd), traymod.WM_APP_TRAY, 0, traymod.WM_LBUTTONUP)


def _thread_error(args):
    log_error(f"thread {getattr(args.thread, 'name', '?')}",
              "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    try:   # native crashes (no Python traceback otherwise) also land in the log
        faulthandler.enable(open(CRASH_LOG + ".native", "a", encoding="utf-8"), all_threads=True)
    except Exception:
        pass
    threading.excepthook = _thread_error
    if not acquire_single_instance(wait_s=15 if "--updated" in sys.argv else 0):
        show_running_copy()
        return
    updater.cleanup_old()
    try:
        traymod.migrate_startup(None if getattr(sys, "frozen", False) else os.path.abspath(__file__))
    except Exception:
        pass
    try:
        App(start_hidden="--tray" in sys.argv).mainloop()
    except Exception:
        tb = traceback.format_exc()
        log_error("fatal", tb)
        ctypes.windll.user32.MessageBoxW(None, f"{APP_NAME} hit an error and has to close.\n\n"
                                         f"Details were saved to:\n{CRASH_LOG}\n\n{tb[-600:]}",
                                         APP_NAME, 0x10)


if __name__ == "__main__":
    main()
