"""Minimal Windows system-tray icon via ctypes (no third-party packages), plus icon file and
start-with-Windows helpers."""
import ctypes, ctypes.wintypes as wt, threading, os, struct, sys

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
user32.DefWindowProcW.argtypes = (wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
user32.DefWindowProcW.restype = LRESULT
user32.CreateWindowExW.restype = wt.HWND
user32.CreateWindowExW.argtypes = (wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID)
user32.LoadImageW.restype = wt.HANDLE
user32.CreatePopupMenu.restype = wt.HMENU
user32.TrackPopupMenu.argtypes = (wt.HMENU, wt.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.LPVOID)
user32.AppendMenuW.argtypes = (wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR)
kernel32.GetModuleHandleW.restype = wt.HMODULE


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
                ("lpszClassName", wt.LPCWSTR)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("hWnd", wt.HWND), ("uID", wt.UINT), ("uFlags", wt.UINT),
                ("uCallbackMessage", wt.UINT), ("hIcon", wt.HICON), ("szTip", wt.WCHAR * 128),
                ("dwState", wt.DWORD), ("dwStateMask", wt.DWORD), ("szInfo", wt.WCHAR * 256),
                ("uVersion", wt.UINT), ("szInfoTitle", wt.WCHAR * 64), ("dwInfoFlags", wt.DWORD),
                ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wt.HICON)]


NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 1, 2, 4, 0x10
WM_APP_TRAY = 0x8000 + 1
WM_LBUTTONUP, WM_RBUTTONUP, WM_COMMAND, WM_CLOSE = 0x202, 0x205, 0x111, 0x10


def write_icon(path, color_fn, size=32):
    """Write a 32bpp .ico whose pixels come from color_fn(x, y) -> '#rrggbb' or None (transparent)."""
    rows = []
    for y in range(size - 1, -1, -1):
        row = b""
        for x in range(size):
            c = color_fn(x, y)
            if c is None:
                row += b"\0\0\0\0"
            else:
                r, g, b = int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)
                row += bytes((b, g, r, 255))
        rows.append(row)
    xor = b"".join(rows)
    andmask = b"\0" * (((size + 31) // 32) * 4 * size)
    bih = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, len(xor) + len(andmask), 0, 0, 0, 0)
    img = bih + xor + andmask
    with open(path, "wb") as f:
        f.write(struct.pack("<HHH", 0, 1, 1))
        f.write(struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(img), 22))
        f.write(img)


class Tray:
    def __init__(self, icon_path, tip, on_command, menu_fn):
        """on_command(cmd) is called from the tray thread with 'open', 'toggle' or 'quit'.
        menu_fn() -> list of (id, label) for the right-click menu (None label = separator)."""
        self.icon_path, self.tip, self.on_command, self.menu_fn = icon_path, tip, on_command, menu_fn
        self.hwnd = None
        self.ready = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()
        self.ready.wait(3)

    def _nid(self):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        return nid

    def _run(self):
        hinst = kernel32.GetModuleHandleW(None)
        self._proc = WNDPROC(self._wndproc)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.lpszClassName = "OverclutchTray"
        user32.RegisterClassW(ctypes.byref(wc))
        self.hwnd = user32.CreateWindowExW(0, wc.lpszClassName, "Overclutch Tray", 0, 0, 0, 0, 0, None, None, hinst, None)
        self.hicon = user32.LoadImageW(None, self.icon_path, 1, 0, 0, 0x10 | 0x40)  # IMAGE_ICON, LOADFROMFILE|DEFAULTSIZE
        nid = self._nid()
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_APP_TRAY
        nid.hIcon = self.hicon
        nid.szTip = self.tip
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))
        self.ready.set()
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _wndproc(self, hwnd, msg, wp, lp):
        if msg == WM_APP_TRAY:
            if lp == WM_LBUTTONUP:
                self.on_command("open")
            elif lp == WM_RBUTTONUP:
                self._menu()
            return 0
        if msg == WM_COMMAND:
            ids = {i: c for i, (c, _) in enumerate(self.menu_fn(), start=1)}
            cmd = ids.get(wp & 0xFFFF)
            if cmd:
                self.on_command(cmd)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wp, lp)

    def _menu(self):
        m = user32.CreatePopupMenu()
        for i, (cmd, label) in enumerate(self.menu_fn(), start=1):
            if label is None:
                user32.AppendMenuW(m, 0x800, 0, None)
            else:
                user32.AppendMenuW(m, 0, i, label)
        pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)
        user32.TrackPopupMenu(m, 0x0020, pt.x, pt.y, 0, self.hwnd, None)  # TPM_RIGHTALIGN? (0x8) / bottom (0x20)
        user32.PostMessageW(self.hwnd, 0, 0, 0)
        user32.DestroyMenu(m)

    def notify(self, title, text):
        nid = self._nid()
        nid.uFlags = NIF_INFO
        nid.szInfoTitle = title[:63]
        nid.szInfo = text[:255]
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def set_tip(self, tip):
        nid = self._nid()
        nid.uFlags = NIF_TIP
        nid.szTip = tip[:127]
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def remove(self):
        if self.hwnd:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid()))
            user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)


# ---------------------------------------------------------------- start with Windows
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "Overclutch"
OLD_RUN_NAMES = ("GMA Rebuild",)


def startup_command(script):
    if getattr(sys, "frozen", False) or not script:
        return f'"{sys.executable}" --tray'
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    return f'"{pyw if os.path.exists(pyw) else exe}" "{script}" --tray'


def get_startup():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
            return True
    except OSError:
        return False


def set_startup(enabled, script):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        for old in OLD_RUN_NAMES:
            try:
                winreg.DeleteValue(k, old)
            except OSError:
                pass
        if enabled:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, startup_command(script))
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except OSError:
                pass


def migrate_startup(script):
    """If start-with-Windows was on under the old name, move it over to this program."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            had_old = False
            for old in OLD_RUN_NAMES:
                try:
                    winreg.QueryValueEx(k, old)
                    had_old = True
                except OSError:
                    pass
        if had_old:
            set_startup(True, script)
    except OSError:
        pass
