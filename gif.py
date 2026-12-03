"""Macro preview GIFs: a small library of files next to the user's data, and a widget that plays one.
Windows' own image code (GDI+) does the decoding, so no extra package is needed."""
import base64, ctypes, ctypes.wintypes as wt, hashlib, os, re, struct, tkinter as tk

MAX_FILE, MAX_SIDE, MAX_FRAMES = 15 * 1024 * 1024, 4000, 2000
MAX_SHARED = 4 * 1024 * 1024           # bigger ones stay out of exported files
NAME = re.compile(r"[0-9a-f]{20}\.gif")

_gdip = None
_shl = ctypes.WinDLL("shlwapi")
_shl.SHCreateMemStream.restype = ctypes.c_void_p
_shl.SHCreateMemStream.argtypes = (ctypes.c_char_p, wt.UINT)
TIME_DIM = (ctypes.c_byte * 16).from_buffer_copy(
    struct.pack("<IHH8s", 0x6AEDBD6D, 0x3FB5, 0x418A, bytes.fromhex("83a67f45229dc872")))


class _Start(ctypes.Structure):
    _fields_ = [("ver", ctypes.c_uint32), ("cb", ctypes.c_void_p), ("a", wt.BOOL), ("b", wt.BOOL)]


def _api():
    global _gdip
    if _gdip is None:
        g = ctypes.WinDLL("gdiplus")
        tok = ctypes.c_size_t()
        if g.GdiplusStartup(ctypes.byref(tok), ctypes.byref(_Start(1, None, False, False)), None):
            raise OSError("pictures can't be shown on this PC")
        P = ctypes.c_void_p
        for n, a in (("GdipCreateBitmapFromStream", (P, P)), ("GdipDisposeImage", (P,)), ("GdipGetImageWidth", (P, P)),
                     ("GdipGetImageHeight", (P, P)), ("GdipImageGetFrameCount", (P, P, P)),
                     ("GdipImageSelectActiveFrame", (P, P, wt.UINT)), ("GdipGetPropertyItemSize", (P, wt.ULONG, P)),
                     ("GdipGetPropertyItem", (P, wt.ULONG, wt.UINT, P)), ("GdipDeleteGraphics", (P,)),
                     ("GdipCreateBitmapFromScan0", (ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, P, P)),
                     ("GdipGetImageGraphicsContext", (P, P)), ("GdipGraphicsClear", (P, wt.DWORD)),
                     ("GdipSetInterpolationMode", (P, ctypes.c_int)), ("GdipSetPixelOffsetMode", (P, ctypes.c_int)),
                     ("GdipDrawImageRectI", (P, P, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)),
                     ("GdipFlush", (P, ctypes.c_int))):
            getattr(g, n).argtypes = a
        _gdip = g
    return _gdip


def _ok(code):
    if code:
        raise ValueError("this GIF can't be read")


def check(data):
    """Raises ValueError when the bytes aren't a GIF we are willing to open."""
    if len(data) > MAX_FILE:
        raise ValueError(f"the GIF is too big (the limit is {MAX_FILE >> 20} MB)")
    if len(data) < 20 or data[:6] not in (b"GIF87a", b"GIF89a"):
        raise ValueError("that isn't a GIF")
    w, h = struct.unpack("<HH", data[6:10])
    if not (0 < w <= MAX_SIDE and 0 < h <= MAX_SIDE):
        raise ValueError(f"the GIF is too large (the limit is {MAX_SIDE} pixels a side)")


class Gif:
    """A decoded GIF. frame(i, w, h, bg) gives a finished frame as PPM bytes."""

    def __init__(self, data):
        check(data)
        g, self.img = _api(), ctypes.c_void_p()
        st = _shl.SHCreateMemStream(data, len(data))
        _ok(not st)
        code = g.GdipCreateBitmapFromStream(st, ctypes.byref(self.img))
        vt = ctypes.cast(ctypes.cast(st, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt[2])(st)       # the picture keeps its own reference
        if code:
            self.img = ctypes.c_void_p()
        _ok(code)
        w, h, n = wt.UINT(), wt.UINT(), wt.UINT()
        _ok(g.GdipGetImageWidth(self.img, ctypes.byref(w)) or g.GdipGetImageHeight(self.img, ctypes.byref(h)) or
            g.GdipImageGetFrameCount(self.img, TIME_DIM, ctypes.byref(n)))
        self.w, self.h, self.n = w.value, h.value, min(n.value, MAX_FRAMES)
        if not 0 < self.n or self.w > MAX_SIDE or self.h > MAX_SIDE:
            raise ValueError("this GIF can't be read")
        self.delays = [100] * self.n
        size = wt.UINT()
        if not g.GdipGetPropertyItemSize(self.img, 0x5100, ctypes.byref(size)) and 24 < size.value < 1 << 20:
            buf = ctypes.create_string_buffer(size.value)
            if not g.GdipGetPropertyItem(self.img, 0x5100, size, buf):
                length = struct.unpack_from("<I", buf.raw, 4)[0]
                head = 24 if ctypes.sizeof(ctypes.c_void_p) == 8 else 16
                cs = struct.unpack_from(f"<{min(length, size.value - head) // 4}I", buf.raw, head)
                for i, c in enumerate(cs[:self.n]):
                    self.delays[i] = min(c, 1000) * 10 if c >= 2 else 100       # like browsers do

    def frame(self, i, w, h, bg=0x17181B):
        g, stride = _api(), (w * 3 + 3) & ~3
        buf = ctypes.create_string_buffer(stride * h)
        bmp, gr = ctypes.c_void_p(), ctypes.c_void_p()
        _ok(g.GdipImageSelectActiveFrame(self.img, TIME_DIM, i))
        _ok(g.GdipCreateBitmapFromScan0(w, h, stride, 0x21808, buf, ctypes.byref(bmp)))
        try:
            _ok(g.GdipGetImageGraphicsContext(bmp, ctypes.byref(gr)))
            g.GdipGraphicsClear(gr, 0xFF000000 | bg)
            g.GdipSetInterpolationMode(gr, 7)          # smooth scaling
            g.GdipSetPixelOffsetMode(gr, 2)
            code = g.GdipDrawImageRectI(gr, self.img, 0, 0, w, h)
            g.GdipFlush(gr, 1)
            g.GdipDeleteGraphics(gr)
            _ok(code)
            raw = buf.raw
        finally:
            g.GdipDisposeImage(bmp)
        if stride != w * 3:
            raw = b"".join(raw[y * stride:y * stride + w * 3] for y in range(h))
        out = bytearray(raw)
        out[0::3], out[2::3] = raw[2::3], raw[0::3]
        return b"P6 %d %d 255\n" % (w, h) + bytes(out)

    def close(self):
        if self.img:
            _api().GdipDisposeImage(self.img)
            self.img = ctypes.c_void_p()


# ---------------------------------------------------------------- the files
def path_of(folder, name):
    """The stored file, or None. Names come from shared files, so only our own pattern is accepted."""
    if not isinstance(name, str) or not NAME.fullmatch(name):
        return None
    p = os.path.join(folder, name)
    return p if os.path.isfile(p) else None


def add(folder, data):
    """Store a GIF and return its name. The same picture is only kept once."""
    Gif(data).close()
    name = hashlib.sha256(data).hexdigest()[:20] + ".gif"
    os.makedirs(folder, exist_ok=True)
    p = os.path.join(folder, name)
    if not os.path.exists(p):
        with open(p + ".tmp", "wb") as f:
            f.write(data)
        os.replace(p + ".tmp", p)
    return name


def pack(folder, names):
    """({name: base64} for an exported file, how many were too big)"""
    out, big = {}, 0
    for n in names:
        p = path_of(folder, n)
        if p and os.path.getsize(p) <= MAX_SHARED:
            with open(p, "rb") as f:
                out[n] = base64.b64encode(f.read()).decode()
        elif p:
            big += 1
    return out, big


def unpack(folder, media):
    """Store the GIFs of an imported file. {old name: stored name} for the ones that are fine."""
    out = {}
    for n, b in list(media.items())[:50] if isinstance(media, dict) else []:
        try:
            data = base64.b64decode(b, validate=True)
            if len(data) <= MAX_SHARED:
                out[n] = add(folder, data)
        except (ValueError, TypeError, OSError):
            pass
    return out


# ---------------------------------------------------------------- the player
class GifView(tk.Label):
    """Plays a GIF for as long as it is on screen."""

    def __init__(self, parent, path, max_w, max_h, bg="#17181b"):
        super().__init__(parent, bg=bg, bd=0, highlightthickness=0)
        self.gif = None
        self.bg, self.i, self.job = int(bg[1:], 16), 0, None
        self.bind("<Destroy>", lambda e: self._end())
        try:
            with open(path, "rb") as f:
                self.gif = Gif(f.read(MAX_FILE + 1))
            k = min(max_w / self.gif.w, max_h / self.gif.h)
            self.size = max(1, round(self.gif.w * k)), max(1, round(self.gif.h * k))
            self.img = tk.PhotoImage(master=self, width=self.size[0], height=self.size[1])
            self.configure(image=self.img)
            self._tick()
        except (OSError, ValueError, tk.TclError) as ex:
            self._end()
            self.configure(text=f"Couldn't show the GIF: {ex}", fg="#9a9ea7")

    def _tick(self):
        self.job = None
        if not self.gif:
            return
        try:
            self.img.configure(data=self.gif.frame(self.i, *self.size, self.bg), format="PPM")
        except (ValueError, tk.TclError):
            return self._end()
        if self.gif.n > 1:
            d = self.gif.delays[self.i]
            self.i = (self.i + 1) % self.gif.n
            self.job = self.after(max(15, d - 8), self._tick)

    def _end(self):
        if self.job:
            try:
                self.after_cancel(self.job)
            except tk.TclError:
                pass
            self.job = None
        if self.gif:
            self.gif.close()
            self.gif = None
