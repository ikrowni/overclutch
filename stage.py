"""The trainer's picture and sound. A thread of its own draws with Windows' GDI+ in step with the screen, so movement stays
smooth no matter what the rest of the app does. Sound goes out as one finished piece per run, and its own position is
the clock the picture follows."""
import array, collections, ctypes, ctypes.wintypes as wt, math, threading, time, tkinter as tk
import gif
import widgets as W
from widgets import px

P, I, FL = ctypes.c_void_p, ctypes.c_int, ctypes.c_float
gdi = ctypes.WinDLL("gdi32")
u32 = ctypes.WinDLL("user32")
wmm = ctypes.WinDLL("winmm")
u32.GetDC.argtypes, u32.GetDC.restype = (wt.HWND,), wt.HDC
u32.ReleaseDC.argtypes = (wt.HWND, wt.HDC)
u32.IsWindow.argtypes = u32.IsWindowVisible.argtypes = (wt.HWND,)
gdi.GetDeviceCaps.argtypes = (wt.HDC, I)
gdi.CreateCompatibleDC.argtypes, gdi.CreateCompatibleDC.restype = (wt.HDC,), wt.HDC
gdi.CreateCompatibleBitmap.argtypes, gdi.CreateCompatibleBitmap.restype = (wt.HDC, I, I), wt.HANDLE
gdi.SelectObject.argtypes, gdi.SelectObject.restype = (wt.HDC, wt.HANDLE), wt.HANDLE
gdi.DeleteObject.argtypes, gdi.DeleteDC.argtypes = (wt.HANDLE,), (wt.HDC,)
gdi.BitBlt.argtypes = (wt.HDC, I, I, I, I, wt.HDC, I, I, wt.DWORD)
try:
    _flush = ctypes.WinDLL("dwmapi").DwmFlush
except (OSError, AttributeError):
    _flush = None


class RectF(ctypes.Structure):
    _fields_ = [(n, FL) for n in "xywh"]


_ready = None


def _gp():
    global _ready
    g = gif._api()
    if _ready is None:
        for n, a in (("GdipCreateFromHDC", (P, P)), ("GdipSetSmoothingMode", (P, I)), ("GdipSetTextRenderingHint", (P, I)),
                     ("GdipCreateSolidFill", (wt.DWORD, P)), ("GdipDeleteBrush", (P,)), ("GdipSetSolidFillColor", (P, wt.DWORD)),
                     ("GdipCreatePath", (I, P)), ("GdipDeletePath", (P,)), ("GdipAddPathArc", (P, FL, FL, FL, FL, FL, FL)),
                     ("GdipClosePathFigure", (P,)), ("GdipFillPath", (P, P, P)), ("GdipDrawPath", (P, P, P)),
                     ("GdipCreatePen1", (wt.DWORD, FL, I, P)), ("GdipDeletePen", (P,)), ("GdipSetPenColor", (P, wt.DWORD)),
                     ("GdipSetPenWidth", (P, FL)), ("GdipDrawLine", (P, P, FL, FL, FL, FL)),
                     ("GdipFillEllipse", (P, P, FL, FL, FL, FL)), ("GdipDrawEllipse", (P, P, FL, FL, FL, FL)),
                     ("GdipFillRectangle", (P, P, FL, FL, FL, FL)),
                     ("GdipCreateFontFamilyFromName", (ctypes.c_wchar_p, P, P)), ("GdipDeleteFontFamily", (P,)),
                     ("GdipCreateFont", (P, FL, I, I, P)), ("GdipDeleteFont", (P,)), ("GdipCreateStringFormat", (I, wt.WORD, P)),
                     ("GdipSetStringFormatAlign", (P, I)), ("GdipSetStringFormatLineAlign", (P, I)),
                     ("GdipSetStringFormatTrimming", (P, I)), ("GdipDeleteStringFormat", (P,)),
                     ("GdipDrawString", (P, ctypes.c_wchar_p, I, P, P, P, P)),
                     ("GdipSetClipRect", (P, FL, FL, FL, FL, I)), ("GdipResetClip", (P,))):
            getattr(g, n).argtypes = a
        _ready = True
    return g


def argb(color, alpha=1.0):
    return (max(0, min(255, round(alpha * 255))) << 24) | int(color[1:], 16)


class Paint:
    """A small set of smooth drawing calls on a memory picture. Use from one thread."""

    def __init__(self, hwnd):
        self.g, self.hwnd, self.w, self.h, self.gr = _gp(), hwnd, 0, 0, P()
        self.mem = self.bmp = self.old = None
        self.brush, self.pen = P(), P()
        self.g.GdipCreateSolidFill(0, ctypes.byref(self.brush))
        self.g.GdipCreatePen1(0, 1.0, 2, ctypes.byref(self.pen))
        self.fonts, self.fmts = {}, {}

    def size(self, w, h):
        if (w, h) == (self.w, self.h):
            return
        self._drop()
        dc = u32.GetDC(self.hwnd)
        self.mem = gdi.CreateCompatibleDC(dc)
        self.bmp = gdi.CreateCompatibleBitmap(dc, w, h)
        self.old = gdi.SelectObject(self.mem, self.bmp)
        u32.ReleaseDC(self.hwnd, dc)
        self.w, self.h = w, h
        self.g.GdipCreateFromHDC(self.mem, ctypes.byref(self.gr))
        self.g.GdipSetSmoothingMode(self.gr, 4)
        self.g.GdipSetPixelOffsetMode(self.gr, 2)
        self.g.GdipSetTextRenderingHint(self.gr, 4)

    def _drop(self):
        if self.gr:
            self.g.GdipDeleteGraphics(self.gr)
            self.gr = P()
        if self.mem:
            gdi.SelectObject(self.mem, self.old)
            gdi.DeleteObject(self.bmp)
            gdi.DeleteDC(self.mem)
            self.mem = None

    def close(self):
        self._drop()
        self.g.GdipDeleteBrush(self.brush)
        self.g.GdipDeletePen(self.pen)
        for f, fam in self.fonts.values():
            self.g.GdipDeleteFont(f)
            self.g.GdipDeleteFontFamily(fam)
        for f in self.fmts.values():
            self.g.GdipDeleteStringFormat(f)
        self.fonts, self.fmts = {}, {}

    def show(self):
        self.g.GdipFlush(self.gr, 1)
        dc = u32.GetDC(self.hwnd)
        if dc:
            gdi.BitBlt(dc, 0, 0, self.w, self.h, self.mem, 0, 0, 0xCC0020)
            u32.ReleaseDC(self.hwnd, dc)

    def clear(self, color):
        self.g.GdipGraphicsClear(self.gr, argb(color))

    def _b(self, color, alpha):
        self.g.GdipSetSolidFillColor(self.brush, argb(color, alpha))
        return self.brush

    def _p(self, color, alpha, width):
        self.g.GdipSetPenColor(self.pen, argb(color, alpha))
        self.g.GdipSetPenWidth(self.pen, width)
        return self.pen

    def box(self, x, y, w, h, r, fill=None, line=None, alpha=1.0, width=1.0, line_alpha=None):
        if w <= 0 or h <= 0 or (alpha <= 0 and not line):
            return
        g, d, path = self.g, max(.1, 2 * min(r, w / 2, h / 2)), P()
        g.GdipCreatePath(0, ctypes.byref(path))
        g.GdipAddPathArc(path, x, y, d, d, 180, 90)
        g.GdipAddPathArc(path, x + w - d, y, d, d, 270, 90)
        g.GdipAddPathArc(path, x + w - d, y + h - d, d, d, 0, 90)
        g.GdipAddPathArc(path, x, y + h - d, d, d, 90, 90)
        g.GdipClosePathFigure(path)
        if fill:
            g.GdipFillPath(self.gr, self._b(fill, alpha), path)
        if line:
            g.GdipDrawPath(self.gr, self._p(line, alpha if line_alpha is None else line_alpha, width), path)
        g.GdipDeletePath(path)

    def rect(self, x, y, w, h, fill, alpha=1.0):
        self.g.GdipFillRectangle(self.gr, self._b(fill, alpha), x, y, w, h)

    def dot(self, x, y, r, fill=None, line=None, alpha=1.0, width=1.0):
        if r <= 0 or alpha <= 0:
            return
        if fill:
            self.g.GdipFillEllipse(self.gr, self._b(fill, alpha), x - r, y - r, 2 * r, 2 * r)
        if line:
            self.g.GdipDrawEllipse(self.gr, self._p(line, alpha, width), x - r, y - r, 2 * r, 2 * r)

    def line(self, x0, y0, x1, y1, color, alpha=1.0, width=1.0):
        self.g.GdipDrawLine(self.gr, self._p(color, alpha, width), x0, y0, x1, y1)

    def text(self, x, y, w, h, s, size, color, alpha=1.0, align="left", bold=False):
        if alpha <= 0 or not s:
            return
        g, k = self.g, (size, bold)
        if k not in self.fonts:
            fam, f = P(), P()
            for name in (("Segoe UI Semibold",) if bold else ()) + ("Segoe UI", "Arial"):
                if not g.GdipCreateFontFamilyFromName(name, None, ctypes.byref(fam)):
                    break
            g.GdipCreateFont(fam, px(size), 0, 2, ctypes.byref(f))
            self.fonts[k] = (f, fam)
        if align not in self.fmts:
            f = P()
            g.GdipCreateStringFormat(0x1000, 0, ctypes.byref(f))       # one line
            g.GdipSetStringFormatAlign(f, {"left": 0, "center": 1, "right": 2}[align])
            g.GdipSetStringFormatLineAlign(f, 1)
            g.GdipSetStringFormatTrimming(f, 3)                        # … when it doesn't fit
            self.fmts[align] = f
        r = RectF(x, y, w, h)
        g.GdipDrawString(self.gr, s, -1, self.fonts[k][0], ctypes.byref(r), self.fmts[align], self._b(color, alpha))

    def clip(self, x, y, w, h):
        self.g.GdipSetClipRect(self.gr, x, y, w, h, 0)

    def unclip(self):
        self.g.GdipResetClip(self.gr)


# ------------------------------------------------------------------ sound
RATE = 22050
SCALE = (392.0, 440.0, 523.25, 587.33, 659.25, 783.99, 880.0, 1046.5)      # sounds fine in any combination


def _tone(freq, ms, vol, kind="note"):
    n = int(RATE * ms / 1000)
    out = array.array("h", bytes(2 * n))
    w = 2 * math.pi * freq / RATE
    edge = max(1, int(RATE * .012))
    tau = RATE * (.03 if kind == "tick" else .22)
    for i in range(n):
        a = min(1.0, i / (RATE * .003)) * min(1.0, (n - i) / edge)
        e = math.exp(-i / tau)
        if kind != "tick":
            e = .25 + .75 * e
        out[i] = int(32767 * vol * a * e * (math.sin(w * i) + .28 * math.sin(2 * w * i) + .1 * math.sin(3 * w * i)) / 1.38)
    return out


_tones = {}


def tone(freq, ms, vol, kind="note"):
    k = (freq, round(ms), vol, kind)
    if k not in _tones:
        if len(_tones) > 200:
            _tones.clear()
        _tones[k] = _tone(*k)
    return _tones[k]


def mix(items, total_ms):
    """One finished piece of sound from [(start ms, tone), ...]."""
    buf = array.array("i", bytes(4 * int(RATE * total_ms / 1000)))
    for at, t in items:
        s = int(RATE * at / 1000)
        n = min(len(t), len(buf) - s)
        if n > 0 and s >= 0:
            buf[s:s + n] = array.array("i", map(int.__add__, buf[s:s + n], t[:n]))
    return array.array("h", [-32767 if v < -32767 else 32767 if v > 32767 else v for v in buf])


def melody(notes, lanes, offset=0.0, vol=.3):
    """[(start, tone)] for notes: every button has its own pitch, and a hold sounds as long as it is held."""
    out, order = [], {k: i for i, k in enumerate(lanes)}
    for k, p, r, *_ in notes:
        f = SCALE[order.get(k, 0) % len(SCALE)]
        out.append((offset + p, tone(f, max(130.0, min(2500.0, round((r - p) / 20) * 20)), vol)))
    return out


class _FMT(ctypes.Structure):
    _fields_ = [("tag", wt.WORD), ("ch", wt.WORD), ("rate", wt.DWORD), ("bps", wt.DWORD), ("align", wt.WORD),
                ("bits", wt.WORD), ("cb", wt.WORD)]


class _HDR(ctypes.Structure):
    _fields_ = [("data", P), ("len", wt.DWORD), ("rec", wt.DWORD), ("user", P), ("flags", wt.DWORD), ("loops", wt.DWORD),
                ("next", P), ("res", P)]


class _TIME(ctypes.Structure):
    _fields_ = [("type", wt.UINT), ("v", wt.DWORD), ("pad", wt.DWORD)]


wmm.waveOutOpen.argtypes = (P, wt.UINT, P, P, P, wt.DWORD)
for _n, _a in (("waveOutPrepareHeader", (P, P, wt.UINT)), ("waveOutUnprepareHeader", (P, P, wt.UINT)),
               ("waveOutWrite", (P, P, wt.UINT)), ("waveOutGetPosition", (P, P, wt.UINT)), ("waveOutReset", (P,)),
               ("waveOutClose", (P,))):
    getattr(wmm, _n).argtypes = _a


class Sound:
    """Plays one piece at a time. Every failure (no speakers, device unplugged) just means silence."""

    def __init__(self):
        self.h, self.hdr, self.buf, self.off = P(), None, None, False

    def play(self, samples):
        self.stop()
        if self.off or not samples:
            return False
        if not self.h:
            fmt = _FMT(1, 1, RATE, RATE * 2, 2, 16, 0)
            if wmm.waveOutOpen(ctypes.byref(self.h), 0xFFFFFFFF, ctypes.byref(fmt), None, None, 0):
                self.h, self.off = P(), True
                return False
        self.buf = samples.tobytes()
        self.hdr = _HDR(ctypes.cast(ctypes.c_char_p(self.buf), P), len(self.buf), 0, None, 0, 0, None, None)
        if wmm.waveOutPrepareHeader(self.h, ctypes.byref(self.hdr), ctypes.sizeof(_HDR)) or \
                wmm.waveOutWrite(self.h, ctypes.byref(self.hdr), ctypes.sizeof(_HDR)):
            self.close()
            return False
        return True

    def pos(self):
        """Milliseconds played, or None."""
        t = _TIME(2)
        if not self.h or wmm.waveOutGetPosition(self.h, ctypes.byref(t), ctypes.sizeof(t)) or t.type != 2:
            return None
        return t.v * 1000 / RATE

    def stop(self):
        if self.h:
            wmm.waveOutReset(self.h)
            if self.hdr is not None:
                wmm.waveOutUnprepareHeader(self.h, ctypes.byref(self.hdr), ctypes.sizeof(_HDR))
                self.hdr = None

    def close(self):
        self.stop()
        if self.h:
            wmm.waveOutClose(self.h)
            self.h = P()


class Clock:
    """Smooth time for one run. With sound it follows what is really being played; without, the PC's clock."""

    def __init__(self, sound, samples):
        self.sound = sound if samples is not None and sound.play(samples) else None
        self.t0, self.n = time.perf_counter(), 0
        self.born, self.end = self.t0, len(samples) * 1000 / RATE if samples is not None else 0

    def ms(self):
        now = time.perf_counter()
        t = (now - self.t0) * 1000
        if self.sound:
            p = self.sound.pos()
            if p is None or p > self.end - 120:       # gone, or nearly over: the PC's clock takes it from here
                self.sound = None
            elif p > 0:
                self.n += 1
                d = p - t
                # the first readings place it, later ones only nudge, so the picture never jumps
                self.t0 -= d / 1000 * (1.0 if self.n == 1 else .25 if self.n < 12 else .02 if abs(d) < 60 else .2)
                t = (now - self.t0) * 1000
            elif now - self.born > .6:
                self.sound = None          # the device never started
            else:
                self.t0 = now
                t = 0.0
        return t


# ------------------------------------------------------------------ the window
def refresh_rate():
    dc = u32.GetDC(None)
    n = gdi.GetDeviceCaps(dc, 116) if dc else 0
    if dc:
        u32.ReleaseDC(None, dc)
    return n


class Stage(tk.Frame):
    """Draws `scene.draw(paint, now)` for every screen refresh while `scene.live()`, and a few times a second otherwise."""

    def __init__(self, parent, scene, height):
        super().__init__(parent, height=height, bg="", highlightthickness=0)
        self.scene, self._stop = scene, threading.Event()
        self.dim = (0, 0)
        self.frames = collections.deque(maxlen=900)      # time of the last frames, for tests
        self.bind("<Configure>", lambda e: setattr(self, "dim", (e.width, e.height)))
        self.bind("<Destroy>", lambda e: e.widget is self and self.halt())
        self._hwnd = self.winfo_id()
        self._th = threading.Thread(target=self._run, daemon=True)
        self._th.start()

    def halt(self):
        self._stop.set()
        if self._th.is_alive() and threading.current_thread() is not self._th:
            self._th.join(1.0)

    def _run(self):
        paint, gap = None, 1 / max(60, min(240, refresh_rate()))
        try:
            paint = Paint(self._hwnd)
            while not self._stop.is_set():
                now = time.perf_counter()
                self.scene.tick(now)
                w, h = self.dim
                shown = w > 8 and h > 8 and u32.IsWindowVisible(self._hwnd)
                live = self.scene.live()
                if shown:
                    paint.size(w, h)
                    self.scene.draw(paint, now)
                    if self._stop.is_set():
                        break
                    paint.show()
                    if live:
                        self.frames.append((now, time.perf_counter() - now))
                if not live:
                    self._stop.wait(.06)
                    continue
                if not (shown and _flush and not _flush()) or time.perf_counter() - now < gap * .8:
                    self._stop.wait(max(.001, gap - (time.perf_counter() - now)))     # Windows gave no pace
        except Exception as ex:
            self.scene.failed(ex)
        finally:
            if paint:
                paint.close()
            self.scene.closed()
