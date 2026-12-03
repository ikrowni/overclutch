"""Open or switch to apps, open links, move the active window, and copy text."""
import ctypes, ctypes.wintypes as wt, os, subprocess, time

user32 = ctypes.WinDLL("user32", use_last_error=True)        # own copies: argtypes here don't affect other modules
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

WINDOW_MOVES = (("Left half", "left"), ("Right half", "right"), ("Top half", "top"), ("Bottom half", "bottom"),
                ("Maximize", "max"), ("Minimize", "min"), ("Restore", "restore"), ("Center", "center"),
                ("Next screen", "next"))
STEP_TYPES = ("launch", "open_url", "window")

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
