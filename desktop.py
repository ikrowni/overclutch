"""Desktop tools: text shortcuts, start-or-focus apps, window moves and layouts, clipboard history.
Privacy rules: what you type is never logged or saved, the clipboard history is off by default and encrypted on disk
with your Windows account, and listed apps (password managers, banks) are skipped."""
import collections, ctypes, ctypes.wintypes as wt, json, os, queue, subprocess, threading, time

user32 = ctypes.WinDLL("user32", use_last_error=True)        # own copies: argtypes here don't affect other modules
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
LRESULT = ctypes.c_ssize_t

BLOCKED_APPS = ["keepass.exe", "keepassxc.exe", "1password.exe", "bitwarden.exe", "lastpass.exe", "dashlane.exe",
                "enpass.exe", "nordpass.exe", "protonpass.exe", "credentialuibroker.exe"]
WINDOW_MOVES = (("Left half", "left"), ("Right half", "right"), ("Top half", "top"), ("Bottom half", "bottom"),
                ("Maximize", "max"), ("Minimize", "min"), ("Restore", "restore"), ("Center", "center"),
                ("Next screen", "next"))
CLIP_ACTIONS = (("Paste as plain text", "plain"), ("Paste UPPERCASE", "upper"), ("Paste lowercase", "lower"),
                ("Paste Title Case", "title"), ("Paste trimmed", "trim"), ("Paste on one line", "oneline"))
STEP_TYPES = ("launch", "open_url", "window", "layout", "clip")

user32.GetForegroundWindow.restype = wt.HWND
user32.GetWindowThreadProcessId.argtypes = (wt.HWND, ctypes.POINTER(wt.DWORD))
for _n in ("IsWindowVisible", "IsIconic", "IsZoomed", "SetForegroundWindow", "BringWindowToTop"):
    getattr(user32, _n).argtypes = (wt.HWND,)
user32.ShowWindow.argtypes = (wt.HWND, ctypes.c_int)
user32.SetWindowPos.argtypes = (wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT)
user32.GetWindowRect.argtypes = (wt.HWND, ctypes.POINTER(wt.RECT))
user32.MonitorFromWindow.argtypes = (wt.HWND, wt.DWORD)
user32.MonitorFromWindow.restype = wt.HANDLE
user32.GetWindowTextW.argtypes = user32.GetClassNameW.argtypes = (wt.HWND, wt.LPWSTR, ctypes.c_int)
user32.GetWindowTextLengthW.argtypes = (wt.HWND,)
user32.IsHungAppWindow.argtypes = (wt.HWND,)
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.OpenProcess.argtypes = (wt.DWORD, wt.BOOL, wt.DWORD)
kernel32.CloseHandle.argtypes = (wt.HANDLE,)
kernel32.QueryFullProcessImageNameW.argtypes = (wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD))


# ---------------------------------------------------------------- windows
def exe_path(hwnd):
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value) if pid.value else None
    if not h:
        return ""
    try:
        buf, n = ctypes.create_unicode_buffer(1024), wt.DWORD(1024)
        return buf.value if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else ""
    finally:
        kernel32.CloseHandle(h)


def exe_name(hwnd):
    return os.path.basename(exe_path(hwnd)).lower()


def _text(fn, hwnd):
    b = ctypes.create_unicode_buffer(256)
    fn(hwnd, b, 256)
    return b.value


SKIP_CLASSES = ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow")


def windows():
    """Normal top-level windows: [(hwnd, exe, class, title)], front to back."""
    out = []
    PROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(h, _):
        if user32.IsWindowVisible(h) and user32.GetWindowTextLengthW(h):
            cls = _text(user32.GetClassNameW, h)
            cloaked = ctypes.c_int(0)
            ctypes.windll.dwmapi.DwmGetWindowAttribute(wt.HWND(h), 14, ctypes.byref(cloaked), 4)
            if cls not in SKIP_CLASSES and not cloaked.value:
                out.append((h, exe_name(h), cls, _text(user32.GetWindowTextW, h)))
        return True
    user32.EnumWindows(PROC(cb), 0)
    return out


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


def _work(mon):
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(mi)
    user32.GetMonitorInfoW(wt.HANDLE(mon), ctypes.byref(mi))
    r = mi.rcWork
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def monitors():
    out = []
    PROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HANDLE, wt.HANDLE, ctypes.POINTER(wt.RECT), wt.LPARAM)
    user32.EnumDisplayMonitors(None, None, PROC(lambda m, dc, r, lp: (out.append(m), True)[1]), 0)
    return out


def rect_of(hwnd):
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def target_rect(do, work, win):
    """Where a window move should put a window: pure arithmetic."""
    x, y, w, h = work
    return {"left": (x, y, w // 2, h), "right": (x + w // 2, y, w - w // 2, h), "top": (x, y, w, h // 2),
            "bottom": (x, y + h // 2, w, h - h // 2),
            "center": (x + (w - min(w, win[2])) // 2, y + (h - min(h, win[3])) // 2, min(w, win[2]), min(h, win[3]))
            }.get(do)


def place(hwnd, rect):
    # asynchronous, so a frozen window can't freeze us
    user32.SetWindowPos(hwnd, None, *rect, 0x4 | 0x10 | 0x4000)


def move_window(do, hwnd=None):
    hwnd = hwnd or user32.GetForegroundWindow()
    if not hwnd or _text(user32.GetClassNameW, hwnd) in SKIP_CLASSES:
        return False
    if do in ("max", "min", "restore"):
        user32.ShowWindowAsync(wt.HWND(hwnd), {"max": 3, "min": 6, "restore": 9}[do])
        return True
    mon = user32.MonitorFromWindow(hwnd, 2)
    zoomed = user32.IsZoomed(hwnd)
    if zoomed:
        user32.ShowWindow(hwnd, 9)
    win, work = rect_of(hwnd), _work(mon)
    if do == "next":
        ms = monitors()
        if len(ms) < 2:
            return False
        i = next((k for k, m in enumerate(ms) if m == mon), 0)
        nw = _work(ms[(i + 1) % len(ms)])
        rect = (nw[0] + int((win[0] - work[0]) * nw[2] / work[2]), nw[1] + int((win[1] - work[1]) * nw[3] / work[3]),
                min(win[2], nw[2]), min(win[3], nw[3]))
    else:
        rect = target_rect(do, work, win)
    if not rect:
        return False
    place(hwnd, rect)
    if do == "next" and zoomed:
        user32.ShowWindowAsync(wt.HWND(hwnd), 3)
    return True


def focus(hwnd):
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    user32.BringWindowToTop(hwnd)
    return bool(user32.SetForegroundWindow(hwnd))


def launch_or_focus(path, args=""):
    """Bring the program's window to the front, or start it if it isn't open."""
    path = os.path.expandvars(path.strip().strip('"'))
    name = os.path.basename(path).lower()
    if name and not name.endswith(".exe"):
        name = name + ".exe" if "." not in name else name
    hit = next((w[0] for w in windows() if w[1] == name), None) if name.endswith(".exe") else None
    if hit and not args:
        return focus(hit)
    if args:
        subprocess.Popen(f'"{path}" {args}', close_fds=True)
    else:
        os.startfile(path)
    return True


def open_url(url):
    if not url.lower().startswith(("http://", "https://")):
        raise ValueError("only http and https links can be opened")
    os.startfile(url)


def capture_layout(skip_pid=0):
    out, pid = [], wt.DWORD()
    for h, exe, cls, title in windows():
        user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if exe and pid.value != skip_pid and not user32.IsIconic(h):
            out.append({"exe": exe, "cls": cls, "rect": rect_of(h), "max": bool(user32.IsZoomed(h))})
    return out


def match_layout(saved, wins):
    """[(hwnd, saved entry)]: same program and class, each window used once."""
    left, out = list(wins), []
    for s in saved:
        hit = next((w for w in left if w[1] == s["exe"] and w[2] == s["cls"]), None) or \
            next((w for w in left if w[1] == s["exe"]), None)
        if hit:
            left.remove(hit)
            out.append((hit[0], s))
    return out


def apply_layout(saved):
    n = 0
    for h, s in match_layout(saved, windows()):
        if user32.IsHungAppWindow(h):
            continue
        if user32.IsZoomed(h) or user32.IsIconic(h):
            user32.ShowWindowAsync(wt.HWND(h), 9)
            time.sleep(0.05)
        place(h, tuple(int(v) for v in s["rect"]))
        if s.get("max"):
            user32.ShowWindowAsync(wt.HWND(h), 3)
        n += 1
    return n


# ---------------------------------------------------------------- clipboard
kernel32.GlobalLock.restype = wt.LPVOID
kernel32.GlobalLock.argtypes = kernel32.GlobalUnlock.argtypes = kernel32.GlobalFree.argtypes = (wt.HANDLE,)
kernel32.GlobalAlloc.restype = wt.HANDLE
kernel32.GlobalAlloc.argtypes = (wt.UINT, ctypes.c_size_t)
kernel32.GlobalSize.restype = ctypes.c_size_t
kernel32.GlobalSize.argtypes = (wt.HANDLE,)
user32.GetClipboardData.restype = wt.HANDLE
user32.SetClipboardData.argtypes = (wt.UINT, wt.HANDLE)
user32.SetClipboardData.restype = wt.HANDLE
user32.OpenClipboard.argtypes = (wt.HWND,)
user32.GetClipboardOwner.restype = wt.HWND
CF_UNICODE = 13
_private = None


def private_formats():
    """Formats password managers set to keep text out of clipboard histories."""
    global _private
    if _private is None:
        _private = [user32.RegisterClipboardFormatW(n) for n in
                    ("ExcludeClipboardContentFromMonitorProcessing", "Clipboard Viewer Ignore")] + \
                   [user32.RegisterClipboardFormatW("CanIncludeInClipboardHistory")]
    return _private


class clipboard:
    def __init__(self, hwnd=None):
        self.hwnd = hwnd

    def __enter__(self):
        for _ in range(20):
            if user32.OpenClipboard(self.hwnd):
                return self
            time.sleep(0.01)
        raise OSError("the clipboard is in use")

    def __exit__(self, *_):
        user32.CloseClipboard()


def _data(fmt):
    h = user32.GetClipboardData(fmt)
    p = kernel32.GlobalLock(h) if h else None
    if not p:
        return None
    try:
        return ctypes.string_at(p, kernel32.GlobalSize(h))
    finally:
        kernel32.GlobalUnlock(h)


def get_text(respect_private=False, limit=200_000):
    """Clipboard text, or None. With respect_private, also None when its owner asked for it not to be recorded."""
    with clipboard():
        if respect_private:
            a, b, can = private_formats()
            if user32.IsClipboardFormatAvailable(a) or user32.IsClipboardFormatAvailable(b):
                return None
            if user32.IsClipboardFormatAvailable(can) and (_data(can) or b"\0")[:4] == b"\0\0\0\0":
                return None
        raw = _data(CF_UNICODE) if user32.IsClipboardFormatAvailable(CF_UNICODE) else None
    if raw is None or len(raw) > limit * 2:
        return None
    return raw.decode("utf-16-le", "ignore").split("\0", 1)[0]


def set_text(text, private=False):
    raw = text.encode("utf-16-le", "surrogatepass") + b"\0\0"
    with clipboard():
        user32.EmptyClipboard()
        h = kernel32.GlobalAlloc(0x2, len(raw))
        ctypes.memmove(kernel32.GlobalLock(h), raw, len(raw))
        kernel32.GlobalUnlock(h)
        if not user32.SetClipboardData(CF_UNICODE, h):
            kernel32.GlobalFree(h)
            raise OSError("couldn't write to the clipboard")
        if private:          # ours or not meant for clipboard histories, including Windows' own
            h = kernel32.GlobalAlloc(0x42, 4)
            if not user32.SetClipboardData(private_formats()[0], h):
                kernel32.GlobalFree(h)


def transform(text, do):
    return {"plain": text, "upper": text.upper(), "lower": text.lower(), "title": text.title(),
            "trim": "\n".join(ln.strip() for ln in text.strip().splitlines()),
            "oneline": " ".join(text.split())}.get(do, text)


class BLOB(ctypes.Structure):
    _fields_ = [("n", wt.DWORD), ("p", ctypes.POINTER(ctypes.c_char))]


def _dpapi(fn, data):
    buf = ctypes.create_string_buffer(data, len(data))
    inp, out = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), BLOB()
    if not fn(ctypes.byref(inp), None, None, None, None, 0x1, ctypes.byref(out)):
        raise OSError("Windows couldn't encrypt or decrypt the data")
    try:
        return ctypes.string_at(out.p, out.n)
    finally:
        kernel32.LocalFree(out.p)


kernel32.LocalFree.argtypes = (wt.LPVOID,)


def protect(data):
    return _dpapi(crypt32.CryptProtectData, data)


def unprotect(data):
    return _dpapi(crypt32.CryptUnprotectData, data)


class ClipHistory:
    """Recent clipboard text. Saved only in encrypted form."""

    def __init__(self, path, blocked=lambda: BLOCKED_APPS, size=50):
        self.path, self.blocked, self.size = path, blocked, size
        self.items, self.lock, self.on, self._seq = [], threading.Lock(), False, None
        self._thread, self.ignore = None, None

    def load(self):
        try:
            with open(self.path, "rb") as f:
                self.items = [str(x) for x in json.loads(unprotect(f.read()))][:self.size]
        except (OSError, ValueError):
            self.items = []

    def save(self):
        try:
            with self.lock:
                raw = json.dumps(self.items).encode()
            tmp = self.path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(protect(raw))
            os.replace(tmp, self.path)
        except OSError:
            pass

    def set_on(self, on):
        if on and not self.on:
            self.load()
            self._seq = user32.GetClipboardSequenceNumber()
            self.on = True
            self._thread = threading.Thread(target=self._watch, daemon=True)
            self._thread.start()
        self.on = on

    def add(self, text):
        if not text or not text.strip():
            return
        with self.lock:
            self.items = ([text] + [t for t in self.items if t != text])[:self.size]
        self.save()

    def remove(self, text):
        with self.lock:
            self.items = [t for t in self.items if t != text]
        self.save()

    def clear(self):
        with self.lock:
            self.items = []
        try:
            os.remove(self.path)
        except OSError:
            pass

    def _blocked_now(self):
        bad = {b.lower() for b in self.blocked()}
        owner = user32.GetClipboardOwner()
        return exe_name(user32.GetForegroundWindow()) in bad or (owner and exe_name(owner) in bad)

    def _watch(self):
        me = threading.current_thread()
        while self.on and self._thread is me:
            seq = user32.GetClipboardSequenceNumber()
            if seq != self._seq:
                self._seq = seq
                try:
                    if not self._blocked_now():
                        t = get_text(respect_private=True)
                        if t and t != self.ignore:
                            self.add(t)
                except OSError:
                    self._seq = None      # busy: try again
            time.sleep(0.25)


# ---------------------------------------------------------------- text shortcuts
def expand(text, now=None, clip=lambda: ""):
    now = now or time.localtime()
    out = text.replace("{date}", time.strftime("%Y-%m-%d", now)).replace("{time}", time.strftime("%H:%M", now))
    return out.replace("{clipboard}", clip() or "") if "{clipboard}" in out else out


END_CHARS = " \r\n\t.,;:!?)]}\"'"


class Typed:
    """The last few typed characters, kept in memory only, matched against the shortcuts."""

    def __init__(self, size=40):
        self.buf = collections.deque(maxlen=size)

    def clear(self):
        self.buf.clear()

    def key(self, ch, shortcuts):
        """Feed one typed character. Returns (shortcut, characters to erase, character to put back) on a match."""
        if ch == "\b":
            if self.buf:
                self.buf.pop()
            return None
        self.buf.append(ch)
        s = "".join(self.buf)
        for sc in shortcuts:
            a = sc.get("abbr", "")
            if not a or not sc.get("on", True):
                continue
            if sc.get("instant"):
                if s.endswith(a):
                    self.clear()
                    return sc, len(a), ""
            elif ch in END_CHARS and s[:-1].endswith(a):
                before = s[:-1][:-len(a)][-1:]
                if not before or not before.isalnum():      # whole words only
                    self.clear()
                    return sc, len(a) + 1, ch
        return None


class KBDLL(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD), ("time", wt.DWORD),
                ("extra", ctypes.c_size_t)]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32.SetWindowsHookExW.restype = wt.HANDLE
user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD)
user32.CallNextHookEx.restype = LRESULT
user32.CallNextHookEx.argtypes = (wt.HANDLE, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32.UnhookWindowsHookEx.argtypes = (wt.HANDLE,)
user32.PostThreadMessageW.argtypes = (wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM)
user32.GetKeyboardLayout.restype = wt.HANDLE
user32.GetKeyboardLayout.argtypes = (wt.DWORD,)
user32.ToUnicodeEx.argtypes = (wt.UINT, wt.UINT, ctypes.c_char_p, wt.LPWSTR, ctypes.c_int, wt.UINT, wt.HANDLE)
MOVES = {0x1B, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2E, 0x5B, 0x5C}     # esc, arrows, home, delete, win


class Hotstrings:
    """Watches typing while switched on, and only outside games. The keyboard hook just queues key codes; a worker
    turns them into characters, so typing is never slowed down."""

    def __init__(self, shortcuts, allowed, output):
        """shortcuts() -> list, allowed(exe) -> bool, output(erase, text): replace what was typed."""
        self.shortcuts, self.allowed, self.output = shortcuts, allowed, output
        self.q, self.typed, self.tid, self.on = queue.SimpleQueue(), Typed(), None, False
        self._lock = threading.Lock()
        self._shift = self._caps = False

    def set_on(self, on):
        with self._lock:
            if on and not self.on:
                self.on, self._shift = True, False
                self._caps = bool(user32.GetKeyState(0x14) & 1)
                ready = threading.Event()
                threading.Thread(target=self._hook, args=(ready,), daemon=True).start()
                threading.Thread(target=self._work, args=(self.q,), daemon=True).start()
                ready.wait(2)
            elif not on and self.on:
                self.on = False
                if self.tid:
                    user32.PostThreadMessageW(self.tid, 0x12, 0, 0)
                self.q.put(None)
                self.q = queue.SimpleQueue()
                self.typed.clear()

    def _hook(self, ready):
        tid = self.tid = kernel32.GetCurrentThreadId()
        q = self.q

        def proc(code, wp, lp):
            if code == 0:
                k = ctypes.cast(lp, ctypes.POINTER(KBDLL)).contents
                if not k.flags & 0x10:      # injected keys (ours or anyone's) never count
                    q.put((k.vkCode, k.scanCode, wp in (0x100, 0x104)))
            return user32.CallNextHookEx(None, code, wp, lp)
        cb = HOOKPROC(proc)
        msg = wt.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        h = user32.SetWindowsHookExW(13, cb, None, 0)
        ready.set()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        if h:
            user32.UnhookWindowsHookEx(h)
        if self.tid == tid:
            self.tid = None

    def char(self, vk, sc, hwnd, mods):
        state = ctypes.create_string_buffer(256)
        for m, v in mods.items():
            state[m] = v
        tid = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wt.DWORD()))
        buf = ctypes.create_unicode_buffer(8)
        # flag 4: leave the keyboard's own accent state alone
        n = user32.ToUnicodeEx(vk, sc, state, buf, 8, 4, user32.GetKeyboardLayout(tid))
        return buf.value[:n] if n > 0 else ""

    def _work(self, q):
        last = None
        while True:
            it = q.get()
            if it is None:
                return
            try:
                last = self._key(it, last)
            except Exception:
                self.typed.clear()

    def _key(self, it, last):
        vk, sc, down = it
        if vk in (0x10, 0xA0, 0xA1):
            self._shift = down
            return last
        if vk == 0x14 and down:
            self._caps = not self._caps
        if not down:
            return last
        hwnd = user32.GetForegroundWindow()
        if hwnd != last:
            self.typed.clear()
        exe = exe_name(hwnd) if hwnd else ""
        if not hwnd or not self.allowed(exe):
            self.typed.clear()
            return hwnd
        down_ = lambda k: bool(user32.GetAsyncKeyState(k) & 0x8000)
        if any(down_(k) for k in (1, 2, 4)) or vk in MOVES:
            self.typed.clear()
            return hwnd
        ctrl, alt = down_(0x11), down_(0x12)
        if ctrl != alt or down_(0x5B) or down_(0x5C):      # a shortcut like Ctrl+V, not typing (AltGr is both)
            if vk not in (0x11, 0x12, 0xA2, 0xA3, 0xA4, 0xA5):
                self.typed.clear()
            return hwnd
        if vk == 0x08:
            ch = "\b"
        elif vk == 0x0D:
            ch = "\r"
        else:
            mods = {0x10: 0x80 if self._shift else 0, 0x14: int(self._caps)}
            if ctrl and alt:
                mods.update({0x11: 0x80, 0x12: 0x80})
            ch = self.char(vk, sc, hwnd, mods)
        for c in ch:
            hit = self.typed.key(c, self.shortcuts())
            if hit:
                sc_, erase, back = hit
                self.output(erase, sc_, back)
                break
        return hwnd

