"""Custom-drawn Tk widgets (no third-party packages). Flat, neutral panels with one accent colour."""
import math, struct, zlib
import tkinter as tk
import tkinter.font as tkfont

# ------------------------------------------------------------------ theme
BG = "#121315"
SIDEBAR = "#0e0f11"
CARD = "#17181b"
CARD_HI = "#1d1f23"
FIELD = "#0f1012"
LINE = "#26282d"
LINE_HI = "#363940"
TEXT = "#e9eaec"
MUTED = "#9a9ea7"
DIM = "#6b6f78"
ACCENT = "#ff8a3d"          # boost orange: the one accent colour, used for selection, focus and live state
ACCENT_DIM = "#8a4a22"
ACCENT_SOFT = "#2a1d14"
ACCENT_LINE = "#6b3f1f"
ON_ACCENT = "#151515"       # text drawn on the accent colour
OK = "#4cc38a"
WARN = "#e5c454"
DANGER = "#ef6b6b"
# older names kept so the rest of the code keeps working
VIOLET, VIOLET_SOFT, VIOLET_LINE = ACCENT, ACCENT_SOFT, ACCENT_LINE
GRAD = [ACCENT_DIM, ACCENT]   # only used for the "running" pulse now; fills are solid

S = 1.0  # DPI scale, set by app at startup


def px(n):
    return int(round(n * S))


F = {}


def init_fonts():
    F.update(
        title=("Segoe UI Variable Display Semib", 18),
        h2=("Segoe UI Variable Display Semib", 12),
        h3=("Segoe UI Variable Display Semib", 11),
        body=("Segoe UI Variable Text", 10),
        semi=("Segoe UI Variable Text Semibold", 10),
        small=("Segoe UI Variable Small", 9),
        smallsemi=("Segoe UI Variable Small Semibol", 8),
        caps=("Segoe UI Variable Text Semibold", 9),
        mono=("Cascadia Mono", 9),
        icon=("Segoe Fluent Icons", 11),
        iconsm=("Segoe Fluent Icons", 9),
        big=("Segoe UI Variable Display Semib", 40),
    )


ICONS = dict(macros="", keys="", timing="", activity="", settings="",
             add="", delete="", back="", play="", copy="", search="",
             up="", down="", close="", repeat="", game="", bolt="",
             press="", release="", wait="", var="", warn="", chevron="",
             stop="", info="", layers="", split="")

KEY_COLORS = {"jump": "#7fb3ff", "move_forward": "#9ad06b", "backward": "#5fb8a8", "air_steer_left": "#d9a25b",
              "air_steer_right": "#c98b4f", "air_roll_left": "#c58ad6", "air_roll_right": "#e07a8c",
              "boost": "#ff8a3d", "powerslide": "#d6c35c", "shift": "#d6c35c"}
EXTRA = ["#8fb8c9", "#b7a0d8", "#a8c97f", "#d8b36a", "#d98b8b", "#7fc4c0"]


def key_color(k):
    if k in KEY_COLORS:
        return KEY_COLORS[k]
    return EXTRA[sum(map(ord, k)) % len(EXTRA)]


def pretty(name):
    special = {"move_forward": "Forward", "backward": "Backward", "mouse_left": "Left Mouse",
               "mouse_right": "Right Mouse", "mouse_middle": "Middle Mouse", "mouse4": "Mouse 4", "mouse5": "Mouse 5",
               "esc": "Esc", "ctrl": "Ctrl", "minus": "-", "equals": "=", "lbracket": "[", "rbracket": "]",
               "semicolon": ";", "quote": "'", "backtick": "`", "backslash": "\\", "comma": ",", "period": ".",
               "slash": "/", "pageup": "Page Up", "pagedown": "Page Down", "capslock": "Caps Lock", "win": "Win"}
    if name in special:
        return special[name]
    if name.startswith("num") and name[3:].isdigit():
        return "Num " + name[3:]
    return name.replace("_", " ").replace("-", " ").strip().title()


VAR_PREFIX = {"wd_": "Wall Dash", "horse_dash_": "Horse Dash", "breezi_": "Breezi", "mawkzy_": "Mawkzy",
              "zap_": "SF Zap"}
VAR_ORDER = ["wd_jump_hold_ms", "wd_gap_ms", "wd_dodge_hold_ms", "wd_dir_hold_after_ms", "wd_recover_ms"]


def pretty_var(k, with_group=True):
    group, rest = "", k
    for p, g in VAR_PREFIX.items():
        if k.startswith(p):
            group, rest = g, k[len(p):]
            break
    rest = rest.replace("betwwen", "between")
    if rest.endswith("_ms"):
        rest = rest[:-3]
    name = rest.replace("_", " ").strip().capitalize()
    return f"{group} · {name}" if (group and with_group) else name


# ------------------------------------------------------------------ drawing helpers
def _rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def mix(a, b, t):
    a, b = _rgb(a), _rgb(b)
    return "#%02x%02x%02x" % tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def grad_at(t, stops=GRAD):
    t = max(0.0, min(1.0, t))
    seg = t * (len(stops) - 1)
    i = min(int(seg), len(stops) - 2)
    return mix(stops[i], stops[i + 1], seg - i)


def rrect(c, x0, y0, x1, y1, r, **kw):
    r = max(0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
           x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return c.create_polygon(pts, smooth=True, **kw)


_smooth = {}


def smooth(master, w, h, *shapes):
    """A picture with clean edges, which a Tk canvas can't draw by itself. Each shape is a rounded box
    (x0, y0, x1, y1, radius, color); a circle is a box with a radius of half its size."""
    key = (str(master.tk), w, h, shapes)
    img = _smooth.get(key)
    if img is None:
        px_ = [[0.0, 0.0, 0.0, 0.0] for _ in range(w * h)]          # premultiplied r, g, b, a
        for x0, y0, x1, y1, r, color in shapes:
            col, cx, cy, hx, hy = _rgb(color), (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
            for y in range(max(0, int(y0) - 1), min(h, int(y1) + 2)):
                for x in range(max(0, int(x0) - 1), min(w, int(x1) + 2)):
                    qx, qy = abs(x + .5 - cx) - hx + r, abs(y + .5 - cy) - hy + r
                    a = .5 - (math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - r)
                    if a > 0:
                        a, p = min(a, 1.0), px_[y * w + x]
                        for i in range(3):
                            p[i] = p[i] * (1 - a) + col[i] * a
                        p[3] = p[3] * (1 - a) + a
        raw = b"".join(b"\0" + bytes(v for p in px_[y * w:y * w + w] for v in (
            *(min(255, round(c / p[3])) if p[3] else 0 for c in p[:3]), round(p[3] * 255))) for y in range(h))

        def chunk(t, d):
            return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
        png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + \
            chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
        if len(_smooth) > 500:
            _smooth.clear()
        img = _smooth[key] = tk.PhotoImage(master=master, data=png, format="png")
    return img


def disc(c, cx, cy, r, fill, ring=None, ring_w=0, **kw):
    """A clean filled circle on a canvas, with an optional ring around it."""
    R = r + ring_w
    n = int(math.ceil(R * 2)) + 2
    shapes = ((n / 2 - R, n / 2 - R, n / 2 + R, n / 2 + R, R, ring),) if ring else ()
    img = smooth(c, n, n, *shapes, (n / 2 - r, n / 2 - r, n / 2 + r, n / 2 + r, r, fill))
    c.keep = getattr(c, "keep", {})
    i = c.create_image(cx, cy, image=img, **kw)
    c.keep[img.name] = img          # Tk doesn't hold on to pictures itself
    return i


class Dot(tk.Canvas):
    """Small status circle."""

    def __init__(self, parent, color, size=10, bg=None):
        super().__init__(parent, width=px(size), height=px(size), bg=bg or bg_of(parent), highlightthickness=0, bd=0)
        self.size, self.color = px(size), None
        self.set(color)

    def set(self, color):
        if color != self.color:
            self.color, self.keep = color, {}
            self.delete("all")
            disc(self, self.size / 2, self.size / 2, self.size / 2 - .5, color)


def grad_rrect(c, x0, y0, x1, y1, r, stops=GRAD, tags=()):
    """Accent-filled rounded rectangle (named for history; it is a solid fill)."""
    return rrect(c, x0, y0, x1, y1, min(r, px(5)), fill=stops[-1], outline="", tags=tags)


def bg_of(w):
    try:
        return w.cget("bg")
    except tk.TclError:
        return BG


# ------------------------------------------------------------------ containers
class Box(tk.Canvas):
    """Rounded panel that hosts a Frame (`.inner`) and grows to fit it."""

    def __init__(self, parent, fill=CARD, outline=LINE, radius=16, pad=16, width=None, **kw):
        super().__init__(parent, bg=bg_of(parent), highlightthickness=0, bd=0, **kw)
        self.fill, self.outline, self.radius, self.pad = fill, outline, px(min(radius, 6)), px(min(pad, 14))
        self.owidth = 1
        self.fixed_w = width
        if width:
            self.configure(width=width)
        self.inner = tk.Frame(self, bg=fill)
        self.win = self.create_window(self.pad, self.pad, window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._fit)
        self.bind("<Configure>", self._draw)

    def _fit(self, e=None):
        h = self.inner.winfo_reqheight() + 2 * self.pad
        if int(self.cget("height")) != h:
            self.configure(height=h)

    def _draw(self, e=None):
        w, h = self.winfo_width(), self.winfo_height()
        self.delete("bg")
        rrect(self, 1, 1, w - 1, h - 1, self.radius, fill=self.fill, outline=self.outline,
              width=self.owidth, tags="bg")
        self.tag_lower("bg")
        self.itemconfigure(self.win, width=max(1, w - 2 * self.pad))

    def set_outline(self, color, width=1):
        if (color, width) != (self.outline, self.owidth):
            self.outline, self.owidth = color, width
            self.itemconfigure("bg", outline=color, width=width)


class Scroll(tk.Frame):
    """Vertically scrolling area with a slim custom scrollbar."""

    def __init__(self, parent, bg=BG):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.bar = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0, width=px(10))
        self.bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.win = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self._update())
        self.canvas.bind("<Configure>", self._resize)
        self.canvas.configure(yscrollcommand=lambda a, b: self._thumb(float(a), float(b)))
        self.bar.bind("<B1-Motion>", self._drag)
        self.bar.bind("<Button-1>", self._drag)
        self._span = (0, 1)

    def _resize(self, e):
        self.canvas.itemconfigure(self.win, width=e.width)
        self._update()

    def _update(self):
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), self.inner.winfo_reqheight()))

    def _thumb(self, a, b):
        self._span = (a, b)
        self.bar.delete("all")
        if b - a >= 0.999:
            return
        h = self.bar.winfo_height()
        rrect(self.bar, px(3), a * h + 2, px(7), b * h - 2, px(3), fill="#2b2d32", outline="")

    def _drag(self, e):
        a, b = self._span
        self.canvas.yview_moveto(max(0, e.y / max(1, self.bar.winfo_height()) - (b - a) / 2))

    def wheel(self, e):
        if self._span[1] - self._span[0] < 0.999:
            self.canvas.yview_scroll(int(-e.delta / 120 * 3), "units")

    def yview(self):
        return self.canvas.yview()[0]

    def restore(self, y):
        self.after(10, lambda: self.canvas.yview_moveto(y))


# ------------------------------------------------------------------ controls
class Btn(tk.Canvas):
    def __init__(self, parent, text="", icon=None, command=None, variant="secondary", small=False,
                 active=False, width=None, font=None):
        self.h = px(32 if small else 38)
        self.text, self.icon, self.command, self.variant, self.active = text, icon, command, variant, active
        self.font = font or (F["smallsemi"] if small else F["semi"])
        f = tkfont.Font(font=self.font)
        fi = tkfont.Font(font=F["iconsm"] if small else F["icon"])
        self.gap = px(8) if (text and icon) else 0
        self.tw = f.measure(text) if text else 0
        self.iw = fi.measure(icon) if icon else 0
        padx = px(12 if small else 16) if text else px(10 if small else 11)
        w = width or (self.tw + self.iw + self.gap + 2 * padx)
        if not text:
            w = self.h
        super().__init__(parent, width=w, height=self.h, bg=bg_of(parent), highlightthickness=0, bd=0,
                         cursor="hand2")
        self.hover = False
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._click)
        self.bind("<Configure>", lambda e: self.draw())

    def _set_hover(self, v):
        self.hover = v
        self.draw()

    def _click(self, e):
        if 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height() and self.command:
            self.command()

    def set(self, text=None, active=None, icon=None):
        if text is not None:
            self.text = text
        if active is not None:
            self.active = active
        if icon is not None:
            self.icon = icon
        self.draw()

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.h
        if w <= 1:
            w = int(self.cget("width"))
        r = px(5)
        fg = TEXT
        v = self.variant
        if v == "primary":
            rrect(self, 0, 0, w, h, r, fill=mix(ACCENT, "#ffffff", .12) if self.hover else ACCENT, outline="")
            fg = ON_ACCENT
        elif v == "chip":
            if self.active:
                rrect(self, 1, 1, w - 1, h - 1, r, fill=ACCENT_SOFT, outline=ACCENT_LINE)
                fg = ACCENT
            else:
                rrect(self, 1, 1, w - 1, h - 1, r, fill=CARD_HI if self.hover else bg_of(self),
                      outline=LINE_HI if self.hover else LINE)
                fg = TEXT if self.hover else MUTED
        elif v == "ghost":
            if self.hover or self.active:
                rrect(self, 0, 0, w, h, r, fill=CARD_HI, outline="")
            fg = TEXT if (self.hover or self.active) else MUTED
        elif v == "danger":
            rrect(self, 1, 1, w - 1, h - 1, r, fill="#2a1717" if self.hover else bg_of(self),
                  outline="#6b2f2f" if self.hover else LINE)
            fg = DANGER if self.hover else MUTED
        elif v == "dashed":
            rrect(self, 1, 1, w - 1, h - 1, r, fill=CARD_HI if self.hover else bg_of(self),
                  outline=LINE_HI if self.hover else "#33363c", dash=() if self.hover else (3, 3))
            fg = TEXT if self.hover else MUTED
        else:
            rrect(self, 1, 1, w - 1, h - 1, r, fill=CARD_HI if self.hover else CARD, outline=LINE_HI)
        total = self.tw + self.iw + self.gap
        x = (w - total) / 2
        if self.icon:
            self.create_text(x + self.iw / 2, h / 2 + 1, text=self.icon, fill=fg,
                             font=F["iconsm"] if self.h < px(36) else F["icon"])
            x += self.iw + self.gap
        if self.text:
            self.create_text(x + self.tw / 2, h / 2, text=self.text, fill=fg, font=self.font)


class Toggle(tk.Canvas):
    def __init__(self, parent, value=False, command=None):
        self.w, self.h = px(38), px(20)
        super().__init__(parent, width=self.w, height=self.h, bg=bg_of(parent), highlightthickness=0, bd=0,
                         cursor="hand2")
        self.value, self.command = bool(value), command
        self.pos = 1.0 if self.value else 0.0
        self.bind("<Button-1>", self._click)
        self.draw()

    def _click(self, e=None):
        self.value = not self.value
        self._animate()
        if self.command:
            self.command(self.value)

    def set(self, v):
        if bool(v) != self.value:
            self.value = bool(v)
            self._animate()

    def _animate(self):
        target = 1.0 if self.value else 0.0
        step = 0.25 if target > self.pos else -0.25
        if abs(target - self.pos) <= 0.25:
            self.pos = target
            self.draw()
            return
        self.pos += step
        self.draw()
        self.after(12, self._animate)

    def draw(self):
        self.delete("all")
        w, h = self.w, self.h
        on = self.pos >= 0.5
        k = h - px(6)
        x = px(3) + self.pos * (w - k - px(6))
        self.img = smooth(self, w, h, (0, 0, w, h, h / 2, ACCENT if on else "#2b2d32"),
                          (x, px(3), x + k, px(3) + k, k / 2, ON_ACCENT if on else "#9a9ea7"))
        self.create_image(0, 0, image=self.img, anchor="nw")


class Slider(tk.Canvas):
    def __init__(self, parent, lo, hi, value, command=None, width=320, step=1):
        self.h = px(26)
        super().__init__(parent, width=width, height=self.h, bg=bg_of(parent), highlightthickness=0, bd=0,
                         cursor="hand2")
        self.lo, self.hi, self.value, self.command, self.step = lo, hi, value, command, step
        self.bind("<Button-1>", self._drag)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", lambda e: self.command and self.command(self.value, True))
        self.bind("<Configure>", lambda e: self.draw())

    def _drag(self, e):
        w = self.winfo_width() - px(20)
        t = max(0, min(1, (e.x - px(10)) / max(1, w)))
        v = self.lo + t * (self.hi - self.lo)
        v = round(v / self.step) * self.step
        if v != self.value:
            self.value = v
            self.draw()
            if self.command:
                self.command(v, False)

    def set(self, v):
        self.value = v
        self.draw()

    def draw(self):
        self.delete("all")
        w = self.winfo_width()
        if w <= 1:
            w = int(self.cget("width"))
        x0, x1, cy = px(10), w - px(10), self.h / 2
        t = 0 if self.hi == self.lo else max(0, min(1, (self.value - self.lo) / (self.hi - self.lo)))
        xv = x0 + t * (x1 - x0)
        self.create_rectangle(x0, cy - px(2), x1, cy + px(2), fill="#2b2d32", outline="")
        if xv - x0 > 1:
            self.create_rectangle(x0, cy - px(2), xv, cy + px(2), fill=ACCENT, outline="")
        r = px(7)
        disc(self, xv, cy, r, TEXT, BG, px(2))


class Dropdown(tk.Canvas):
    """Button showing the current value; opens a dark menu. options = list of (label, value) or
    ("--", heading) tuples."""

    def __init__(self, parent, value, options, command=None, width=170, label_fn=None, small=False):
        self.h = px(30 if small else 34)
        super().__init__(parent, width=px(width), height=self.h, bg=bg_of(parent), highlightthickness=0, bd=0,
                         cursor="hand2")
        self.value, self.options, self.command = value, options, command
        self.label_fn = label_fn or (lambda v: next((l for l, x in options if x == v and l != "--"), str(v)))
        self.hover = False
        self.bind("<Enter>", lambda e: self._h(True))
        self.bind("<Leave>", lambda e: self._h(False))
        self.bind("<Button-1>", self._open)
        self.bind("<Configure>", lambda e: self.draw())

    def _h(self, v):
        self.hover = v
        self.draw()

    def _open(self, e=None):
        m = tk.Menu(self, tearoff=0, bg=CARD_HI, fg=TEXT, activebackground=ACCENT, activeforeground=ON_ACCENT,
                    bd=0, relief="flat", font=F["body"], disabledforeground=DIM)
        for label, val in self.options:
            if label == "--":
                if m.index("end") is not None:
                    m.add_separator()
                m.add_command(label=val.upper(), state="disabled", font=F["caps"])
            else:
                m.add_command(label=("  ✓  " if val == self.value else "      ") + label,
                              command=lambda v=val: self._pick(v))
        m.tk_popup(self.winfo_rootx(), self.winfo_rooty() + self.h + 2)

    def _pick(self, v):
        self.value = v
        self.draw()
        if self.command:
            self.command(v)

    def draw(self):
        self.delete("all")
        w = self.winfo_width()
        if w <= 1:
            w = int(self.cget("width"))
        rrect(self, 1, 1, w - 1, self.h - 1, px(5), fill=CARD_HI if self.hover else FIELD,
              outline=LINE_HI if self.hover else LINE)
        self.create_text(px(11), self.h / 2, text=self.label_fn(self.value), fill=TEXT, font=F["body"], anchor="w")
        self.create_text(w - px(14), self.h / 2 + 1, text=ICONS["chevron"], fill=DIM, font=F["iconsm"])


MORE, LIST_VIEW, GRID_VIEW, INFO = "", "", "", ""


def popup_menu(anchor, items, align_right=False):
    """Dark menu under `anchor`. items = [(label, command)] with (None, None) as a separator; a label starting
    with '!' is drawn as a destructive action."""
    m = tk.Menu(anchor, tearoff=0, bg=CARD_HI, fg=TEXT, activebackground=ACCENT, activeforeground=ON_ACCENT,
                bd=0, relief="flat", font=F["body"])
    for lab, cmd in items:
        if lab is None:
            m.add_separator()
        elif lab.startswith("!"):
            m.add_command(label="   " + lab[1:] + "   ", command=cmd, foreground=DANGER)
        else:
            m.add_command(label="   " + lab + "   ", command=cmd)
    m.update_idletasks()
    x = anchor.winfo_rootx() + (anchor.winfo_width() - m.winfo_reqwidth() if align_right else 0)
    m.tk_popup(x, anchor.winfo_rooty() + anchor.winfo_height() + px(4))


class Tooltip:
    """Small dark tip that fades in next to a widget while the mouse rests on it."""

    def __init__(self, widget, text, delay=350):
        self.widget, self.text, self.delay = widget, text, delay
        self.tip = self.job = None
        widget.bind("<Enter>", self._enter, add="+")
        widget.bind("<Leave>", self._leave, add="+")
        widget.bind("<ButtonPress>", self._leave, add="+")

    def _enter(self, e=None):
        self._cancel()
        self.job = self.widget.after(self.delay, self._show)

    def _leave(self, e=None):
        self._cancel()
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None

    def _cancel(self):
        if self.job:
            self.widget.after_cancel(self.job)
            self.job = None

    def _show(self):
        if not self.widget.winfo_exists():
            return
        t = self.tip = tk.Toplevel(self.widget, bg=LINE_HI)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        t.attributes("-alpha", 0.0)
        tk.Label(t, text=self.text, font=F["small"], fg=TEXT, bg=CARD_HI, justify="left", wraplength=px(340),
                 padx=px(10), pady=px(7)).pack(padx=1, pady=1)
        t.update_idletasks()
        x = self.widget.winfo_rootx()
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + px(6)
        sw = self.widget.winfo_screenwidth()
        t.geometry(f"+{min(x, sw - t.winfo_reqwidth() - px(8))}+{y}")

        def fade(a):
            if self.tip is t and t.winfo_exists():
                t.attributes("-alpha", min(a, 0.97))
                if a < 0.97:
                    t.after(16, fade, a + 0.2)
        fade(0.2)


def tween(widget, steps, frame, done=None, ms=16):
    """Run frame(t) for t in (0, 1] over `steps` animation frames."""
    def step(i):
        if not widget.winfo_exists():
            return
        frame(i / steps)
        if i < steps:
            widget.after(ms, step, i + 1)
        elif done:
            done()
    step(1)


class Entry(tk.Entry):
    """Text box with room between the text and its edges."""
    PAD = 6

    def pack(self, **kw):
        kw["ipady"] = max(0, kw.get("ipady", 0) - px(self.PAD) + px(1))      # the room already adds some height
        super().pack(**kw)


def entry(parent, value, width=8, on_commit=None, font=None, justify="right"):
    e = Entry(parent, width=width, bg=FIELD, fg=TEXT, insertbackground=TEXT, relief="flat", bd=px(Entry.PAD),
                 font=font or F["body"], highlightthickness=1, highlightbackground=LINE, highlightcolor=ACCENT,
                 justify=justify, selectbackground=ACCENT_LINE)
    e.insert(0, str(value))
    if on_commit:
        e.bind("<Return>", lambda ev: (on_commit(e.get()), parent.focus_set()))
        e.bind("<FocusOut>", lambda ev: on_commit(e.get()))
    return e


def label(parent, text, font=None, fg=TEXT, **kw):
    return tk.Label(parent, text=text, font=font or F["body"], fg=fg, bg=bg_of(parent), **kw)


class Badges(tk.Canvas):
    """Facts about a macro as one quiet line ("2-Stage · Repeat"); only problems get colour."""

    def __init__(self, parent, items):
        f = tkfont.Font(font=F["small"])
        sep = "  ·  "
        h = px(20)
        width = sum(f.measure(t) for t, _ in items) + f.measure(sep) * max(0, len(items) - 1)
        super().__init__(parent, height=h, width=max(1, width + 2), bg=bg_of(parent), highlightthickness=0, bd=0)
        x = 0
        for i, (t, c) in enumerate(items):
            if i:
                self.create_text(x, h / 2, text=sep, fill=DIM, font=F["small"], anchor="w")
                x += f.measure(sep)
            self.create_text(x, h / 2, text=t, fill=DANGER if c == "rose" else MUTED, font=F["small"], anchor="w")
            x += f.measure(t)


# ------------------------------------------------------------------ hotkey chips
PAD_TEXT = {"lb": "LB", "rb": "RB", "lt": "LT", "rt": "RT", "start": "Start", "select": "Back", "l3": "LS",
            "r3": "RS", "guide": "Guide", "touchpad": "Touchpad", "capture": "Capture"}
PAD_ARROW = {"dpad_up": "↑", "dpad_down": "↓", "dpad_left": "←", "dpad_right": "→"}
FACE = {"a": "#16a34a", "b": "#dc2626", "x": "#2563eb", "y": "#ca8a04"}


def hotkey_text(h):
    if h.startswith("gamepad_"):
        n = h[8:]
        if n in PAD_ARROW:
            return "D-Pad " + {"dpad_up": "Up", "dpad_down": "Down", "dpad_left": "Left", "dpad_right": "Right"}[n]
        if n.startswith("btn") and n[3:].isdigit():
            return "Button " + n[3:]
        return PAD_TEXT.get(n, n.upper())
    return pretty(h) if len(h) > 2 else h.upper()


class HotkeyChip(tk.Canvas):
    def __init__(self, parent, hotkeys, empty_text="No hotkey"):
        self.hotkeys = list(hotkeys or [])
        self.empty_text = empty_text
        self.h = px(28)
        super().__init__(parent, height=self.h, width=px(10), bg=bg_of(parent), highlightthickness=0, bd=0)
        self.held = set()
        self.draw()

    def set_held(self, held):
        hs = {h for h in self.hotkeys if h in held}
        if hs != self.held:
            self.held = hs
            self.draw()

    def draw(self):
        self.delete("all")
        f = tkfont.Font(font=F["smallsemi"])
        x, h = 0, self.h
        if not self.hotkeys:
            self.create_text(0, h / 2, text=self.empty_text, fill=DIM, font=F["small"], anchor="w")
            self.configure(width=f.measure(self.empty_text) + px(6))
            return
        for i, hk in enumerate(self.hotkeys):
            if i:
                self.create_text(x + px(8), h / 2, text="+", fill=DIM, font=F["small"])
                x += px(16)
            held = hk in self.held
            txt = hotkey_text(hk)
            is_pad = hk.startswith("gamepad_")
            n = hk[8:] if is_pad else ""
            g = px(20) if is_pad else 0
            w = f.measure(txt) + px(18) + (g + px(4) if is_pad else 0)
            rrect(self, x, 1, x + w, h - 2, px(4), fill=ACCENT if held else CARD_HI, outline=ACCENT if held else LINE_HI)
            tx = x + px(9)
            if is_pad:
                cx, cy, r = x + px(4) + g / 2, h / 2, g / 2
                if n in FACE:
                    disc(self, cx, cy, r, FACE[n])
                    self.create_text(cx, cy, text=n.upper(), fill="#fff", font=F["smallsemi"])
                    txt = {"a": "A Button", "b": "B Button", "x": "X Button", "y": "Y Button"}[n]
                    w = f.measure(txt) + px(18) + g + px(4)
                else:
                    rrect(self, cx - r, cy - r, cx + r, cy + r, px(6), fill="#2f3238", outline="")
                    self.create_text(cx, cy, text=PAD_ARROW.get(n, "•"), fill="#fff", font=F["smallsemi"])
                tx = x + g + px(10)
            self.create_text(tx, h / 2, text=txt, fill=ON_ACCENT if held else TEXT, font=F["smallsemi"], anchor="w")
            x += w
        self.configure(width=x + 2)


# ------------------------------------------------------------------ controller view
class ControllerView(tk.Canvas):
    BODY = [(60, 30), (90, 36), (150, 36), (180, 30), (205, 32), (222, 55), (232, 100), (232, 135), (218, 148),
            (200, 145), (182, 125), (170, 108), (148, 104), (92, 104), (70, 108), (58, 125), (40, 145), (22, 148),
            (8, 135), (8, 100), (18, 55), (35, 32)]

    def __init__(self, parent, width=220):
        self.k = width / 240
        super().__init__(parent, width=width, height=int(158 * self.k), bg=bg_of(parent), highlightthickness=0,
                         bd=0)
        self.items = {}
        self.state = (frozenset(), 0.0, True)
        self._draw()

    def _p(self, *xy):
        return [v * self.k for v in xy]

    def _draw(self):
        k = self._p
        self.create_polygon(k(*[c for pt in self.BODY for c in pt]), smooth=True, fill="#141518",
                            outline="#33363c", width=1.2)
        def rr(name, x0, y0, x1, y1, r, text=None):
            self.items[name] = rrect(self, *k(x0, y0, x1, y1), r * self.k, fill="#1d1f23", outline="#363940")
            if text:
                self.create_text(*k((x0 + x1) / 2, (y0 + y1) / 2), text=text, fill=DIM, font=("Segoe UI Variable Small Semibol", max(6, int(7 * self.k))))
        def circ(name, cx, cy, r, text=None):
            self.items[name] = self.create_oval(*k(cx - r, cy - r, cx + r, cy + r), fill="#1d1f23", outline="#363940")
            if text:
                self.create_text(*k(cx, cy), text=text, fill=DIM, font=("Segoe UI Variable Small Semibol", max(6, int(7 * self.k))))
        rr("lt", 52, 6, 82, 17, 4, "LT")
        rr("rt", 158, 6, 188, 17, 4, "RT")
        rr("lb", 42, 20, 90, 29, 4, "LB")
        rr("rb", 150, 20, 198, 29, 4, "RB")
        circ("l3", 68, 64, 14)
        self.stick = self.create_oval(*k(62, 58, 74, 70), fill="#43464d", outline="")
        rr("dpad_up", 86.5, 78, 97.5, 89, 2.5)
        rr("dpad_down", 86.5, 95, 97.5, 106, 2.5)
        rr("dpad_left", 78, 86.5, 89, 97.5, 2.5)
        rr("dpad_right", 95, 86.5, 106, 97.5, 2.5)
        circ("r3", 150, 92, 13)
        circ("y", 172, 49, 7.5, "Y")
        circ("x", 158, 63, 7.5, "X")
        circ("b", 186, 63, 7.5, "B")
        circ("a", 172, 77, 7.5, "A")
        circ("select", 107, 62, 4.5)
        circ("start", 133, 62, 4.5)
        circ("guide", 120, 47, 8)

    def update_state(self, held, stick_x, connected=True):
        st = (frozenset(h[8:] for h in held if h.startswith("gamepad_")), round(stick_x, 2), connected)
        if st == self.state:
            return
        self.state = st
        on, sx, _ = st
        for name, item in self.items.items():
            if name in on:
                col = FACE.get(name, VIOLET)
                self.itemconfigure(item, fill=col, outline=mix(col, "#ffffff", .5))
            else:
                self.itemconfigure(item, fill="#1d1f23", outline="#363940")
        dx = sx * 6 * self.k
        self.coords(self.stick, *self._p(62, 58, 74, 70))
        self.move(self.stick, dx, 0)
        self.itemconfigure(self.stick, fill=VIOLET if abs(sx) > .2 else "#43464d")


# ------------------------------------------------------------------ timeline
TICK_MS = 1000 / 120


def compute_bars(steps, dv):
    t, opened, bars, order = 0.0, {}, [], []
    for s in steps:
        ty = s["type"]
        if ty in ("press", "release"):
            k = s["key"]
            if k not in order:
                order.append(k)
            if ty == "press":
                opened.setdefault(k, t)
            else:
                bars.append((k, opened.pop(k, t), t, False))
        elif ty == "tap":
            k = s["key"]
            if k not in order:
                order.append(k)
            hold = s.get("hold_ms", 10)
            bars.append((k, t, t + hold, False))
            t += hold
        elif ty == "delay":
            t += s.get("ms", 0)
        elif ty == "delay_var":
            t += dv.get(s.get("var"), s.get("default_ms", 0))
    for k, st in opened.items():
        bars.append((k, st, t, True))
    return bars, order, t


class MiniTimeline(tk.Canvas):
    def __init__(self, parent, steps, dv, width=260, height=40, empty="No steps yet"):
        super().__init__(parent, width=width, height=px(height), bg=bg_of(parent), highlightthickness=0, bd=0)
        self.steps, self.dv, self.empty = steps, dv, empty
        self.bind("<Configure>", lambda e: self.draw())

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        rrect(self, 0, 0, w - 1, h - 1, px(9), fill="#101113", outline="#222429")
        bars, order, total = compute_bars(self.steps, self.dv)
        if not order:
            self.create_text(w / 2, h / 2, text=self.empty, fill=DIM, font=F["small"])
            return
        total = max(total, 1)
        rows = len(order)
        top, bot, lx = px(7), h - px(7), px(10)
        rh = (bot - top) / rows
        for k, a, b, op in bars:
            r = order.index(k)
            y = top + r * rh + rh / 2
            x0 = lx + a / total * (w - 2 * lx)
            x1 = max(x0 + px(3), lx + b / total * (w - 2 * lx))
            th = max(2, min(px(4), rh - 1))
            rrect(self, x0, y - th / 2, x1, y + th / 2, th / 2, fill=key_color(k), outline="")


class PianoRoll(tk.Canvas):
    LBL = 118

    def __init__(self, parent, steps, dv, mappings, on_hover=None, tick=TICK_MS):
        self.rows_h = px(28)
        bars, order, total = compute_bars(steps, dv)
        h = px(20) + max(1, len(order)) * self.rows_h + px(28)
        super().__init__(parent, height=h, bg=bg_of(parent), highlightthickness=0, bd=0)
        self.bars, self.order, self.total, self.mappings = bars, order, total, mappings
        self.on_hover, self.tick = on_hover, tick     # tick: one game tick in ms, 0 = no grid
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda e: on_hover and on_hover(None))
        self.hit = []

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        rrect(self, 0, 0, w - 1, h - 1, px(12), fill="#0f1012", outline="#222429")
        if not self.order:
            self.create_text(w / 2, h / 2, text="No key presses yet — add steps below", fill=DIM, font=F["small"])
            return
        lx, rx, top = px(self.LBL), w - px(16), px(12)
        total = max(self.total, 1)
        span = rx - lx
        X = lambda t: lx + t / total * span
        bottom = top + len(self.order) * self.rows_h
        # game-tick grid
        tick_px = self.tick / total * span
        if self.tick and tick_px >= px(9):
            n = 0
            while n * self.tick <= total:
                x = X(n * self.tick)
                self.create_line(x, top - px(4), x, bottom + px(2), fill="#1a1b1e")
                n += 1
        # axis labels
        nice = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000]
        step = next((s for s in nice if s / total * span >= px(56)), 5000)
        t = 0
        while t <= total + 0.01:
            x = X(t)
            self.create_line(x, bottom + px(2), x, bottom + px(6), fill="#33363c")
            self.create_text(x, bottom + px(15), text=f"{t:g} ms" if t else "0", fill=DIM, font=F["small"])
            t += step
        self.hit = []
        for i, k in enumerate(self.order):
            y = top + i * self.rows_h
            if i:
                self.create_line(px(12), y, rx, y, fill="#191a1d")
            cy = y + self.rows_h / 2
            rrect(self, px(14), cy - px(4), px(22), cy + px(4), px(2), fill=key_color(k), outline="")
            name = pretty(k)
            real = self.mappings.get(k)
            self.create_text(px(30), cy, text=name, fill=MUTED, font=F["small"], anchor="w")
            if real and real != k:
                pass
        for k, a, b, op in self.bars:
            i = self.order.index(k)
            cy = top + i * self.rows_h + self.rows_h / 2
            x0, x1 = X(a), max(X(a) + px(4), X(b))
            col = key_color(k)
            short = (b - a) < self.tick - 0.02 and not op
            if short:
                rrect(self, x0 - px(3), cy - px(10), x1 + px(3), cy + px(10), px(7), fill="", outline=WARN, width=1.5)
            rrect(self, x0, cy - px(7), x1, cy + px(7), px(5), fill=col, outline="")
            self.create_line(x0 + px(4), cy - px(6), x1 - px(4), cy - px(6), fill=mix(col, "#ffffff", .45))
            if op:
                self.create_text(x1 + px(6), cy, text="held…", fill=DIM, font=F["small"], anchor="w")
            self.hit.append((x0 - px(3), cy - px(10), x1 + px(3), cy + px(10), k, a, b, op, short))

    def _motion(self, e):
        if not self.on_hover:
            return
        for x0, y0, x1, y1, k, a, b, op, short in self.hit:
            if x0 <= e.x <= x1 and y0 <= e.y <= y1:
                d = b - a
                msg = f"{pretty(k)} → {pretty(self.mappings.get(k, k))}   ·   down at {round(a, 2):g} ms, held {round(d, 2):g} ms " + \
                      (f"({d / self.tick:.1f} game ticks)" if self.tick else "") + ("   ·   still held at end" if op else "")
                if short:
                    msg += f"   ⚠ shorter than one game tick ({self.tick:.1f} ms) — the game may miss it"
                self.on_hover(msg)
                return
        self.on_hover(None)


class Histogram(tk.Canvas):
    """How many values fall in each range (ms). Hover a bar for its count."""
    EDGES = (0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5)

    def __init__(self, parent, values, height=190):
        super().__init__(parent, height=px(height), bg=bg_of(parent), highlightthickness=0)
        e = self.EDGES
        self.counts = [0] * (len(e) + 1)
        for v in values:
            self.counts[next((i for i, x in enumerate(e) if v < x), len(e))] += 1
        self.names = [f"< {e[0]:g}"] + [f"{a:g}–{b:g}" for a, b in zip(e, e[1:])] + [f"{e[-1]:g}+"]
        self.hot = None
        self.bind("<Configure>", lambda ev: self.draw())
        self.bind("<Motion>", lambda ev: self._at(ev.x))
        self.bind("<Leave>", lambda ev: self._at(None))

    def _at(self, x):
        hot = None
        if x is not None:
            hot = min(len(self.counts) - 1, int(x / max(1, self.winfo_width()) * len(self.counts)))
        if hot != self.hot:
            self.hot = hot
            self.draw()

    def draw(self):
        self.delete("all")
        w, h, n = self.winfo_width(), self.winfo_height(), len(self.counts)
        if w < 50:
            return
        total, top, base, slot = max(1, sum(self.counts)), max(self.counts) or 1, h - px(24), w / n
        self.create_line(0, base, w, base, fill=LINE_HI)
        for i, c in enumerate(self.counts):
            x0, x1 = i * slot + slot * 0.14, (i + 1) * slot - slot * 0.14
            if c:
                y = base - max(px(2), (base - px(24)) * c / top)
                self.create_rectangle(x0, y, x1, base, outline="", fill=mix(ACCENT, TEXT, 0.35) if i == self.hot
                                      else ACCENT)
                if i == self.hot or c == top:
                    self.create_text((x0 + x1) / 2, y - px(9), fill=TEXT, font=F["small"],
                                     text=f"{c:,} ({c / total * 100:.1f}%)" if i == self.hot else f"{c:,}")
            self.create_text((x0 + x1) / 2, base + px(13), text=self.names[i] + (" ms" if i == n - 1 else ""),
                             fill=TEXT if i == self.hot else DIM, font=F["small"])
