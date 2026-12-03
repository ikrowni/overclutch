"""Input/output engine: XInput controller + keyboard/mouse polling, SendInput output, foreground-app
detection for game profiles, a recorder, and macro execution with staged / repeat semantics."""
import collections, ctypes, ctypes.wintypes as wt, threading, time, random, os
import coach
import precision
import logic
from logic import (all_steps, full_hotkey, layer_by_id, layer_of, layers_of, mode_of, scope_rank, trigger_of,
                   triggers_clash)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
winmm = ctypes.WinDLL("winmm")
winmm.timeBeginPeriod(1)      # keeps animations smooth; macro timing does not depend on it
precision.prepare_process()

# ---------------------------------------------------------------- output (SendInput)
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _U)]


user32.SendInput.argtypes = (wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, KEYEVENTF_SCANCODE = 0x1, 0x2, 0x4, 0x8
MOUSEEVENTF_MOVE, MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_VIRTUALDESK, MOUSEEVENTF_WHEEL = 0x1, 0x8000, 0x4000, 0x0800

# key name -> (scancode, extended, virtual-key)
KEYS = {}
for i, ch in enumerate("1234567890"):
    KEYS[ch] = (0x02 + i, False, ord(ch))
for row, start in (("qwertyuiop", 0x10), ("asdfghjkl", 0x1E), ("zxcvbnm", 0x2C)):
    for i, ch in enumerate(row):
        KEYS[ch] = (start + i, False, ord(ch.upper()))
for i in range(10):
    KEYS[f"f{i+1}"] = (0x3B + i, False, 0x70 + i)
for i, sc in enumerate((0x52, 0x4F, 0x50, 0x51, 0x4B, 0x4C, 0x4D, 0x47, 0x48, 0x49)):
    KEYS[f"num{i}"] = (sc, False, 0x60 + i)
KEYS.update({
    "f11": (0x57, False, 0x7A), "f12": (0x58, False, 0x7B),
    "esc": (0x01, False, 0x1B), "tab": (0x0F, False, 0x09), "enter": (0x1C, False, 0x0D),
    "space": (0x39, False, 0x20), "shift": (0x2A, False, 0x10), "ctrl": (0x1D, False, 0x11),
    "alt": (0x38, False, 0x12), "backspace": (0x0E, False, 0x08), "capslock": (0x3A, False, 0x14),
    "minus": (0x0C, False, 0xBD), "equals": (0x0D, False, 0xBB), "lbracket": (0x1A, False, 0xDB),
    "rbracket": (0x1B, False, 0xDD), "semicolon": (0x27, False, 0xBA), "quote": (0x28, False, 0xDE),
    "backtick": (0x29, False, 0xC0), "backslash": (0x2B, False, 0xDC), "comma": (0x33, False, 0xBC),
    "period": (0x34, False, 0xBE), "slash": (0x35, False, 0xBF),
    "up": (0x48, True, 0x26), "down": (0x50, True, 0x28), "left": (0x4B, True, 0x25), "right": (0x4D, True, 0x27),
    "insert": (0x52, True, 0x2D), "delete": (0x53, True, 0x2E), "home": (0x47, True, 0x24),
    "end": (0x4F, True, 0x23), "pageup": (0x49, True, 0x21), "pagedown": (0x51, True, 0x22),
    "win": (0x5B, True, 0x5B),
})
# name -> (down flag, up flag, vk, xbutton data)
MOUSE = {"mouse_left": (0x0002, 0x0004, 0x01, 0), "mouse_right": (0x0008, 0x0010, 0x02, 0),
         "mouse_middle": (0x0020, 0x0040, 0x04, 0), "mouse4": (0x0080, 0x0100, 0x05, 1),
         "mouse5": (0x0080, 0x0100, 0x06, 2)}
OUTPUT_KEYS = sorted(KEYS) + sorted(MOUSE)


def _send(inp):
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def send_key(name, down):
    name = name.lower()
    inp = INPUT()
    if name in MOUSE:
        inp.type = 0
        d, u, _, x = MOUSE[name]
        inp.u.mi.dwFlags = d if down else u
        inp.u.mi.mouseData = x
    elif name in KEYS:
        sc, ext, _ = KEYS[name]
        inp.type = 1
        inp.u.ki.wScan = sc
        inp.u.ki.dwFlags = KEYEVENTF_SCANCODE | (KEYEVENTF_EXTENDEDKEY if ext else 0) | (0 if down else KEYEVENTF_KEYUP)
    else:
        return
    _send(inp)


def send_char(unit):
    """Type one UTF-16 code unit."""
    for up in (False, True):
        inp = INPUT()
        inp.type = 1
        inp.u.ki.wScan = unit
        inp.u.ki.dwFlags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0)
        _send(inp)


def text_units(text):
    raw = text.encode("utf-16-le", "surrogatepass")
    return [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]


def mouse_move(x, y):
    vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    vw, vh = max(1, user32.GetSystemMetrics(78)), max(1, user32.GetSystemMetrics(79))
    inp = INPUT()
    inp.type = 0
    inp.u.mi.dx = int((x - vx) * 65535 / max(1, vw - 1))
    inp.u.mi.dy = int((y - vy) * 65535 / max(1, vh - 1))
    inp.u.mi.dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
    _send(inp)


def mouse_turn(dx, dy=0):
    inp = INPUT()
    inp.type = 0
    inp.u.mi.dx, inp.u.mi.dy = int(dx), int(dy)
    inp.u.mi.dwFlags = MOUSEEVENTF_MOVE
    _send(inp)


def media_key(what):
    """Work the music keys: "media" (play or pause) or "mute"."""
    for up in (0, KEYEVENTF_KEYUP):
        inp = INPUT()
        inp.type = 1
        inp.u.ki.wVk = {"media": 0xB3, "mute": 0xAD}[what]
        inp.u.ki.dwFlags = up | KEYEVENTF_EXTENDEDKEY
        _send(inp)


_gdi = ctypes.WinDLL("gdi32")
_u2 = ctypes.WinDLL("user32")          # own copy: argtypes here don't affect anything else
_gdi.GetPixel.argtypes, _gdi.GetPixel.restype = (wt.HDC, ctypes.c_int, ctypes.c_int), wt.DWORD
_u2.GetDC.argtypes, _u2.GetDC.restype = (wt.HWND,), wt.HDC
_u2.ReleaseDC.argtypes = (wt.HWND, wt.HDC)
_u2.MonitorFromWindow.argtypes, _u2.MonitorFromWindow.restype = (wt.HWND, wt.DWORD), wt.HANDLE
_u2.GetMonitorInfoW.argtypes = (wt.HANDLE, wt.LPVOID)
_u2.GetWindowRect.argtypes = (wt.HWND, ctypes.POINTER(wt.RECT))


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


def pixel(x, y):
    """(r, g, b) of a point on the screen, or None."""
    dc = _u2.GetDC(None)
    try:
        v = _gdi.GetPixel(dc, int(x), int(y))
    finally:
        _u2.ReleaseDC(None, dc)
    return None if v == 0xFFFFFFFF else (v & 255, v >> 8 & 255, v >> 16 & 255)


def fills_screen(hwnd=None):
    """Does the active window cover its whole monitor, the way games do?"""
    hwnd = hwnd or user32.GetForegroundWindow()
    if not hwnd:
        return True
    mi, r = MONITORINFO(), wt.RECT()
    mi.cbSize = ctypes.sizeof(mi)
    _u2.GetMonitorInfoW(_u2.MonitorFromWindow(hwnd, 2), ctypes.byref(mi))
    _u2.GetWindowRect(hwnd, ctypes.byref(r))
    m = mi.rcMonitor
    return r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom


def mouse_scroll(clicks):
    inp = INPUT()
    inp.type = 0
    inp.u.mi.mouseData = ctypes.c_uint32(int(clicks * 120)).value
    inp.u.mi.dwFlags = MOUSEEVENTF_WHEEL
    _send(inp)


def cursor_pos():
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


# ---------------------------------------------------------------- foreground app detection
kernel32.OpenProcess.restype = wt.HANDLE
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def exe_of_window(hwnd):
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = wt.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return os.path.basename(buf.value)
    finally:
        kernel32.CloseHandle(h)
    return None


advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
user32.GetForegroundWindow.restype = wt.HWND
user32.GetWindowThreadProcessId.argtypes = (wt.HWND, ctypes.POINTER(wt.DWORD))
kernel32.OpenProcess.argtypes = (wt.DWORD, wt.BOOL, wt.DWORD)
kernel32.CloseHandle.argtypes = (wt.HANDLE,)
kernel32.QueryFullProcessImageNameW.argtypes = (wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD))
advapi32.OpenProcessToken.argtypes = (wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE))
advapi32.GetTokenInformation.argtypes = (wt.HANDLE, ctypes.c_int, wt.LPVOID, wt.DWORD, ctypes.POINTER(wt.DWORD))
advapi32.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
advapi32.GetSidSubAuthorityCount.argtypes = (wt.LPVOID,)
advapi32.GetSidSubAuthority.restype = ctypes.POINTER(wt.DWORD)
advapi32.GetSidSubAuthority.argtypes = (wt.LPVOID, wt.DWORD)


def integrity_level(pid):
    """A process's integrity level (0x2000 = normal, 0x3000 = administrator), or None when Windows won't say."""
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    tok = wt.HANDLE()
    try:
        if not advapi32.OpenProcessToken(h, 0x8, ctypes.byref(tok)):     # TOKEN_QUERY
            return None
        n = wt.DWORD()
        advapi32.GetTokenInformation(tok, 25, None, 0, ctypes.byref(n))   # TokenIntegrityLevel
        buf = ctypes.create_string_buffer(max(n.value, 16))
        if not advapi32.GetTokenInformation(tok, 25, buf, len(buf), ctypes.byref(n)):
            return None
        sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        return advapi32.GetSidSubAuthority(sid, advapi32.GetSidSubAuthorityCount(sid)[0] - 1)[0]
    finally:
        if tok:
            kernel32.CloseHandle(tok)
        kernel32.CloseHandle(h)


OWN_INTEGRITY = integrity_level(os.getpid())


def input_blocked(pid):
    """True when Windows will drop our input to this process because it runs with higher rights than we do
    (SendInput reports success anyway). Unknown counts as not blocked, so protected games don't raise false alarms."""
    lvl = integrity_level(pid) if pid else None
    return bool(lvl is not None and OWN_INTEGRITY is not None and lvl > OWN_INTEGRITY)


def window_texts(hwnd):
    """(title, class) of a window."""
    t, c = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(wt.HWND(hwnd), t, 256)
    user32.GetClassNameW(wt.HWND(hwnd), c, 256)
    return t.value, c.value


def foreground():
    """(exe name, pid) of the active window."""
    hwnd = user32.GetForegroundWindow()
    pid = wt.DWORD()
    if hwnd:
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return (exe_of_window(hwnd) if hwnd else None), pid.value


def open_apps():
    """(exe, window title) for visible top-level windows, for the profile app picker."""
    out = {}
    WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0:
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            exe = exe_of_window(hwnd)
            if exe and exe.lower() not in ("explorer.exe", "textinputhost.exe", "applicationframehost.exe"):
                out.setdefault(exe, buf.value)
        return True
    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return sorted(out.items(), key=lambda kv: kv[0].lower())


# ---------------------------------------------------------------- input (XInput + keyboard/mouse)
class XINPUT_GAMEPAD(ctypes.Structure):
    _fields_ = [("wButtons", wt.WORD), ("bLeftTrigger", ctypes.c_ubyte), ("bRightTrigger", ctypes.c_ubyte),
                ("sThumbLX", ctypes.c_short), ("sThumbLY", ctypes.c_short),
                ("sThumbRX", ctypes.c_short), ("sThumbRY", ctypes.c_short)]


class XINPUT_STATE(ctypes.Structure):
    _fields_ = [("dwPacketNumber", wt.DWORD), ("Gamepad", XINPUT_GAMEPAD)]


class XINPUT_VIBRATION(ctypes.Structure):
    _fields_ = [("wLeftMotorSpeed", wt.WORD), ("wRightMotorSpeed", wt.WORD)]


_xinput = None
for dll in ("xinput1_4", "xinput1_3", "xinput9_1_0"):
    try:
        _xinput = ctypes.WinDLL(dll)
        break
    except OSError:
        pass

PAD_BITS = {"dpad_up": 0x0001, "dpad_down": 0x0002, "dpad_left": 0x0004, "dpad_right": 0x0008,
            "start": 0x0010, "select": 0x0020, "l3": 0x0040, "r3": 0x0080, "lb": 0x0100, "rb": 0x0200,
            "a": 0x1000, "b": 0x2000, "x": 0x4000, "y": 0x8000}

# ---- DirectInput / HID controllers (PlayStation, Switch Pro, generic pads) through winmm's joystick API.
# Buttons are mapped onto the Xbox names by position, so macros work the same whatever pad is used.
try:
    _winmm = ctypes.WinDLL("winmm")
except OSError:
    _winmm = None


class JOYINFOEX(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("dwFlags", wt.DWORD), ("dwXpos", wt.DWORD), ("dwYpos", wt.DWORD),
                ("dwZpos", wt.DWORD), ("dwRpos", wt.DWORD), ("dwUpos", wt.DWORD), ("dwVpos", wt.DWORD),
                ("dwButtons", wt.DWORD), ("dwButtonNumber", wt.DWORD), ("dwPOV", wt.DWORD),
                ("dwReserved1", wt.DWORD), ("dwReserved2", wt.DWORD)]


class JOYCAPSW(ctypes.Structure):
    _fields_ = [("wMid", wt.WORD), ("wPid", wt.WORD), ("szPname", wt.WCHAR * 32),
                ("wXmin", wt.UINT), ("wXmax", wt.UINT), ("wYmin", wt.UINT), ("wYmax", wt.UINT),
                ("wZmin", wt.UINT), ("wZmax", wt.UINT), ("wNumButtons", wt.UINT), ("wPeriodMin", wt.UINT),
                ("wPeriodMax", wt.UINT), ("wRmin", wt.UINT), ("wRmax", wt.UINT), ("wUmin", wt.UINT),
                ("wUmax", wt.UINT), ("wVmin", wt.UINT), ("wVmax", wt.UINT), ("wCaps", wt.UINT),
                ("wMaxAxes", wt.UINT), ("wNumAxes", wt.UINT), ("wMaxButtons", wt.UINT),
                ("szRegKey", wt.WCHAR * 32), ("szOEMVxD", wt.WCHAR * 260)]


JOY_RETURNALL = 0xFF
# button number (1-based) -> Xbox-style name
DI_MAPS = {
    "playstation": {1: "x", 2: "a", 3: "b", 4: "y", 5: "lb", 6: "rb", 7: "lt", 8: "rt", 9: "select",
                    10: "start", 11: "l3", 12: "r3", 13: "guide", 14: "touchpad"},
    "nintendo": {1: "a", 2: "b", 3: "x", 4: "y", 5: "lb", 6: "rb", 7: "lt", 8: "rt", 9: "select", 10: "start",
                 11: "l3", 12: "r3", 13: "guide", 14: "capture"},
    "generic": {1: "a", 2: "b", 3: "x", 4: "y", 5: "lb", 6: "rb", 7: "select", 8: "start", 9: "l3", 10: "r3"},
}
VENDOR_KIND = {0x054C: "playstation", 0x057E: "nintendo", 0x045E: "xbox"}
KIND_LABEL = {"xbox": "Xbox controller", "playstation": "PlayStation controller", "nintendo": "Switch controller",
              "generic": "Controller"}
POV_DIRS = [(0, "dpad_up"), (9000, "dpad_right"), (18000, "dpad_down"), (27000, "dpad_left")]


def _pov_names(pov):
    if pov > 36000:            # centred (0xFFFF)
        return ()
    out = []
    for ang, n in POV_DIRS:
        d = abs(pov - ang)
        if min(d, 36000 - d) < 6750:   # within 67.5 degrees -> diagonals press two directions
            out.append(n)
    return out


def find_directinput_pads():
    """List (id, kind, name, caps) for connected winmm joysticks."""
    if not _winmm:
        return []
    out = []
    try:
        n = _winmm.joyGetNumDevs()
    except Exception:
        return []
    for i in range(min(n, 16)):
        ji = JOYINFOEX(dwSize=ctypes.sizeof(JOYINFOEX), dwFlags=JOY_RETURNALL)
        if _winmm.joyGetPosEx(i, ctypes.byref(ji)) != 0:
            continue
        caps = JOYCAPSW()
        if _winmm.joyGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) != 0:
            continue
        kind = VENDOR_KIND.get(caps.wMid, "generic")
        out.append((i, kind, caps.szPname or KIND_LABEL[kind], caps))
    return out


POLL_VKS = {k: v[2] for k, v in KEYS.items()}
POLL_VKS.update({k: v[2] for k, v in MOUSE.items()})


class InputState:
    """Polls controller + keyboard/mouse at ~1 kHz; exposes the set of currently held input names.
    Also tracks the foreground app and can record keyboard/mouse input with timings."""

    def __init__(self):
        self.held = set()
        self.stick_x = 0.0
        self.controller = None       # slot index while a pad is connected, else None
        self.controller_kind = None  # "xbox" / "playstation" / "nintendo" / "generic"
        self.controller_api = None   # "xinput" / "directinput"
        self._next_scan = 0.0
        self._di = None              # (id, kind, caps) of the DirectInput pad in use
        self.lx = self.ly = self.rx = self.ry = 0.0     # sticks, -1..1, up and right positive
        self.fg_exe = None
        self.fg_title = self.fg_class = ""
        self.fg_blocked = False      # the active window runs as administrator and we don't
        self._fg_pid = None
        self.on_press = []      # callbacks(name)
        self.on_release = []    # callbacks(name)
        self.on_focus = []      # callbacks() after the active window changed
        self.trace = None       # deque of (t_ms, name, down) while practising, sticks included
        self._dirs = set()
        self.recording = None   # list of (t_ms, name, down) while recording
        self._rec_t0 = 0.0
        threading.Thread(target=self._run, daemon=True).start()

    def is_held(self, name):
        return name in self.held

    def start_recording(self):
        self._rec_t0 = time.perf_counter()
        self.recording = []

    def stop_recording(self):
        ev, self.recording = self.recording or [], None
        return ev

    def start_trace(self):
        self.trace = collections.deque(maxlen=20000)

    def read_trace(self):
        out, tr = [], self.trace
        while tr:
            out.append(tr.popleft())
        return out

    def _poll_pad(self, names):
        """Read the active pad. Empty XInput slots and winmm devices are slow to query, so searching for a
        newly plugged-in controller only happens once a second; the pad in use is read every loop."""
        now = time.perf_counter()
        if self.controller_api == "xinput" and self._read_xinput(self.controller, names):
            return
        if self.controller_api == "directinput" and self._read_di(names):
            return
        if self.controller_api is not None:     # the pad we had went away
            self.controller = self.controller_kind = self.controller_api = self._di = None
            self.stick_x = self.lx = self.ly = self.rx = self.ry = 0.0
            self._next_scan = 0.0
        if now < self._next_scan:
            return
        self._next_scan = now + 1.0
        if _xinput:
            for i in range(4):
                if self._read_xinput(i, names):
                    self.controller, self.controller_api, self.controller_kind = i, "xinput", "xbox"
                    return
        for i, kind, _name, caps in find_directinput_pads():
            if kind == "xbox":      # an Xbox pad that XInput didn't report; read it through winmm anyway
                kind = "generic"
            self._di = (i, kind, caps)
            if self._read_di(names):
                self.controller, self.controller_api, self.controller_kind = i, "directinput", kind
                return
        self._di = None

    def _read_xinput(self, i, names):
        st = XINPUT_STATE()
        if _xinput.XInputGetState(i, ctypes.byref(st)) != 0:
            return False
        g = st.Gamepad
        for n, bit in PAD_BITS.items():
            if g.wButtons & bit:
                names.add("gamepad_" + n)
        if g.bLeftTrigger > 60:
            names.add("gamepad_lt")
        if g.bRightTrigger > 60:
            names.add("gamepad_rt")
        self.stick_x = self.lx = g.sThumbLX / 32767.0
        self.ly, self.rx, self.ry = g.sThumbLY / 32767.0, g.sThumbRX / 32767.0, g.sThumbRY / 32767.0
        return True

    def _read_di(self, names):
        if not self._di:
            return False
        i, kind, caps = self._di
        ji = JOYINFOEX(dwSize=ctypes.sizeof(JOYINFOEX), dwFlags=JOY_RETURNALL)
        if _winmm.joyGetPosEx(i, ctypes.byref(ji)) != 0:
            return False
        bmap = DI_MAPS[kind]
        b = ji.dwButtons
        for bit in range(32):
            if b & (1 << bit):
                names.add("gamepad_" + bmap.get(bit + 1, f"btn{bit + 1}"))
        for n in _pov_names(ji.dwPOV):
            names.add("gamepad_" + n)
        span = max(1, caps.wXmax - caps.wXmin)
        x = ((ji.dwXpos - caps.wXmin) / span) * 2 - 1
        self.stick_x = 0.0 if abs(x) < 0.08 else max(-1.0, min(1.0, x))

        def axis(v, lo, hi):
            return max(-1.0, min(1.0, (v - lo) / max(1, hi - lo) * 2 - 1))
        self.lx, self.ly = self.stick_x, -axis(ji.dwYpos, caps.wYmin, caps.wYmax)
        if kind == "playstation":      # only its right stick is at a known place; other pads vary
            self.rx = axis(ji.dwZpos, caps.wZmin, caps.wZmax)
            self.ry = -axis(ji.dwRpos, caps.wRmin, caps.wRmax)
        return True

    def rumble(self, pattern):
        """Buzz the controller: pattern = [(strength 0-1, on_ms, off_ms), ...]. XInput pads only."""
        if self.controller_api != "xinput" or not _xinput or self.controller is None:
            return
        idx = self.controller

        def run():
            try:
                for strength, on_ms, off_ms in pattern:
                    v = int(65535 * strength)
                    _xinput.XInputSetState(idx, ctypes.byref(XINPUT_VIBRATION(v, v)))
                    time.sleep(on_ms / 1000)
                    _xinput.XInputSetState(idx, ctypes.byref(XINPUT_VIBRATION(0, 0)))
                    time.sleep(off_ms / 1000)
            except Exception:
                pass
        threading.Thread(target=run, daemon=True).start()

    def controller_label(self):
        if self.controller is None:
            return None
        return KIND_LABEL.get(self.controller_kind, "Controller")

    def _run(self):
        last_kb = last_fg = 0.0
        kb_names = set()
        while True:
            names = set()
            self._poll_pad(names)
            now = time.perf_counter()
            if self.recording is not None or self.trace is not None or now - last_kb > 0.004:
                last_kb = now
                kb_names = {k for k, vk in POLL_VKS.items() if user32.GetAsyncKeyState(vk) & 0x8000}
            if now - last_fg > 0.25:
                last_fg = now
                try:
                    was = (self.fg_exe, self.fg_title, self.fg_class)
                    self.fg_exe, pid = foreground()
                    self.fg_title, self.fg_class = window_texts(user32.GetForegroundWindow() or 0)
                    if was != (self.fg_exe, self.fg_title, self.fg_class):
                        for cb in list(self.on_focus):
                            cb()
                    if pid != self._fg_pid:
                        self._fg_pid = pid
                        self.fg_blocked = input_blocked(pid)
                except Exception:
                    pass
            names |= kb_names
            pressed, released = names - self.held, self.held - names
            self.held = names
            tr = self.trace
            if tr is not None:
                dirs = coach.stick_names(self.lx, self.ly, self.rx, self.ry, self._dirs)
                t = now * 1000
                tr.extend([(t, n, False) for n in released] + [(t, n, False) for n in self._dirs - dirs] +
                          [(t, n, True) for n in pressed] + [(t, n, True) for n in dirs - self._dirs])
                self._dirs = dirs
            rec = self.recording
            if rec is not None:
                t = (now - self._rec_t0) * 1000
                rec.extend((t, n, True) for n in pressed if not n.startswith("gamepad_"))
                rec.extend((t, n, False) for n in released if not n.startswith("gamepad_"))
            for n in pressed:
                for cb in list(self.on_press):
                    try:
                        cb(n)
                    except Exception:
                        pass
            for n in released:
                for cb in list(self.on_release):
                    try:
                        cb(n)
                    except Exception:
                        pass
            time.sleep(0.001)


def events_to_steps(events, strip=()):
    """Turn recorded (t, name, down) events into press/release/delay steps."""
    ev = [e for e in events if e[1] not in strip]
    steps, last = [], None
    for t, name, down in sorted(ev, key=lambda e: e[0]):
        if last is not None:
            gap = round(t - last)
            if gap > 0:
                steps.append({"type": "delay", "ms": gap})
        steps.append({"type": "press" if down else "release", "key": name})
        last = t
    # drop a leading release (e.g. the click that started recording) and trailing presses' partners
    while steps and steps[0]["type"] in ("release", "delay"):
        steps.pop(0)
    while steps and steps[-1]["type"] == "delay":
        steps.pop()
    return steps


# ---------------------------------------------------------------- profiles
def active_profiles(data, fg_exe, title="", cls=""):
    return {p["id"] for p in data.get("profiles", [])
            if p.get("enabled", True) and logic.context_matches(p, fg_exe, title, cls)}


def active_now(data, inputs):
    return active_profiles(data, inputs.fg_exe, getattr(inputs, "fg_title", ""), getattr(inputs, "fg_class", ""))


def profile_of(data, pid):
    return next((p for p in data.get("profiles", []) if p["id"] == pid), None)


# ---------------------------------------------------------------- macro execution
class Run:
    """One playing macro: its stop token, its timeline and the keys it is holding down."""

    def __init__(self, m, test=False):
        self.m, self.test, self.stop, self.down = m, test, precision.StopToken(), set()
        self.clock = precision.Clock(self.stop)


class Executor:
    """Runs macros. Semantics:
    - Stage 1 runs (looping back-to-back while the hotkey is held if stage1_repeat_while_held).
    - Staged macros: if the hotkey is still held after stage 1, stage 2 runs; otherwise it waits
      `stage2_window_ms` (100 ms) for a second press. Stage 2 loops while held if flagged.
    - Toggle macros repeat, and latch macros keep their keys down, until pressed again or their context goes away.
    - Sequence macros play a press lane, loop a hold lane while held, then play a release lane.
    - Conditional ("Both") macros pick the left/right variant from the left stick direction.
    - A macro already running ignores duplicate triggers.
    Macros only fire when their profile is active (its app is in front, or it has no apps = global)."""

    def __init__(self, store, inputs, log=print, on_toggle=None, on_panic=None,
                 on_blocked=None, on_fire=None):
        self.store, self.inputs, self.log, self.on_toggle = store, inputs, log, on_toggle
        self.on_panic, self.on_blocked, self.on_fire = on_panic, on_blocked, on_fire
        self.timing = precision.TimingLog()
        self.active = set()
        self.runs = set()
        self.lock = threading.RLock()   # guards `runs` and every press, so nothing is sent after a stop
        self._lost = set()       # keys let go while an administrator window was eating our input
        self.enabled = True
        self.suspended = False   # e.g. while recording
        self.capturing = False   # while a key/hotkey is being assigned
        self._stops = 0          # counts stop-alls, so a pending tap/hold decision knows it was called off
        self._resolving = set()  # tap/hold decisions in progress
        self.latched = []        # layers switched on by toggle / one-shot keys, newest first
        self._seq = {}           # where each macro is in "one action per press" mode: id -> (index, time)
        self._up = {}            # when each button was last let go (for debounce)
        self.sticks = StickKeys(self)
        self.flick = FlickStick(self)
        self.rules = {}          # program (lower case) -> risk level, from the game rules file
        self._pixel_at = 0.0
        inputs.on_press.append(self._on_press)
        for name, cb in (("on_release", self._on_release), ("on_focus", self.check_focus)):
            if hasattr(inputs, name):
                getattr(inputs, name).append(cb)

    def _key(self, m, action):
        p = profile_of(self.store.data, m.get("profile"))
        return (p or {}).get("mappings", {}).get(action, action)

    def set_enabled(self, v):
        self.enabled = v
        if not v:
            self.stop_all()
        if self.on_toggle:
            self.on_toggle(v)

    def panic(self):
        """Stop every macro now and let go of every key they hold. Macros stay switched on."""
        n = self.stop_all()
        if n:
            self.log(f"Stopped {n} running macro{'s' if n > 1 else ''} (stop key)")
            if self.on_panic:
                self.on_panic(n)

    def _on_press(self, name):
        pk = self.store.data["settings"].get("panic_key") or []
        if name in pk and all(h == name or self.inputs.is_held(h) for h in pk):
            if self.runs or self._resolving:
                return self.panic()      # works even while paused, recording or assigning keys
        if self.capturing:      # the user is assigning a key in the app: don't fire macros or the master key
            return
        s = self.store.data["settings"]
        if self._bouncing(name):
            return
        if name == s.get("master_toggle_key"):
            self.set_enabled(not self.enabled)
            self.log(f"Macros {'enabled' if self.enabled else 'paused'} (master key)")
            return
        if not self.enabled or self.suspended:
            return
        if self._layer_key(name, s):      # layer keys only switch layers; they never fire anything themselves
            return
        act = active_now(self.store.data, self.inputs)
        ready = [m for m in self.store.data["macros"] if m.get("enabled") and name in (m.get("hotkey") or []) and
                 m.get("profile", "global") in act and
                 all(h == name or self.inputs.is_held(h) for h in m["hotkey"])]
        hits = []
        for l in self.active_layers() + [None]:
            hits = [m for m in ready if layer_of(m, s) == (l["id"] if l else "base")]
            if hits:
                if l and l.get("mode") == "sticky" and l["id"] in self.latched:
                    self.latched.remove(l["id"])
                break
            if l and not l.get("pass"):
                break
        if not hits:
            return
        top = max(len(m["hotkey"]) for m in hits)     # a combo beats its own parts: LB+Left wins over plain Left
        hits = [m for m in hits if len(m["hotkey"]) == top]
        ranks = {p["id"]: scope_rank(p) for p in self.store.data.get("profiles", [])}
        best = max(ranks.get(m.get("profile", "global"), 0) for m in hits)   # the app's own macros beat Global's
        hits = [m for m in hits if ranks.get(m.get("profile", "global"), 0) == best]
        waiting = {}
        for m in hits:
            t = trigger_of(m)
            if t in ("press", "both"):
                self.trigger(m)
            if t != "press":
                waiting.setdefault(tuple(sorted(m["hotkey"])), []).append(m)
        for hk, ms in waiting.items():
            key = (hk, tuple(sorted(m["id"] for m in ms)))
            if key not in self._resolving:
                self._resolving.add(key)
                threading.Thread(target=self._resolve, args=(ms, key), daemon=True).start()

    def _bouncing(self, name):
        ms = self.store.data["settings"].get("debounce_ms", 0)
        return bool(ms) and time.perf_counter() - self._up.get(name, -1e9) < ms / 1000

    def _on_release(self, name):
        self._up[name] = time.perf_counter()

    def active_layers(self):
        """Layers in effect, strongest first."""
        ls = layers_of(self.store.data["settings"])
        held = [l for l in reversed(ls) if l.get("mode", "hold") == "hold" and
                all(self.inputs.is_held(k) for k in l["keys"])]
        held.sort(key=lambda l: -len(l["keys"]))
        by = {l["id"]: l for l in ls if l.get("mode", "hold") != "hold"}
        return held + [by[i] for i in list(self.latched) if i in by]

    def _layer_key(self, name, s):
        done = [l for l in layers_of(s) if name in l["keys"] and
                all(k == name or self.inputs.is_held(k) for k in l["keys"])]
        if not done:
            return False
        l = max(done, key=lambda l: len(l["keys"]))
        if l.get("mode", "hold") != "hold":
            self.set_layer(l["id"], l["id"] not in self.latched)
        return True

    def set_layer(self, lid, on):
        """Switch an on/off layer."""
        with self.lock:
            if on == (lid in self.latched):
                return
            if on:
                self.latched.insert(0, lid)
            else:
                self.latched.remove(lid)
        l = layer_by_id(self.store.data["settings"], lid)
        self.log(f"Layer {l['name'] if l else lid} {'on' if on else 'off'}")

    def check_focus(self):
        """The active window changed: end toggled macros whose game or app is no longer in front."""
        act = active_now(self.store.data, self.inputs)
        with self.lock:
            self._halt([r for r in self.runs if not r.test and mode_of(r.m) in ("toggle", "latch", "flow", "script") and
                        r.m.get("profile", "global") not in act and not r.stop.is_set()])

    def _resolve(self, ms, key):
        """Work out what one press turned into: tap (let go before the hold time), hold, double tap, and the
        release itself."""
        gen = self._stops
        hk = ms[0]["hotkey"]
        kinds = {}
        for m in ms:
            kinds.setdefault(trigger_of(m), []).append(m)
        s = self.store.data["settings"]
        wants_release = "release" in kinds or "both" in kinds

        def down():
            return all(self.inputs.is_held(h) for h in hk)

        def alive():
            return gen == self._stops and self.enabled and not self.suspended and not self.capturing

        def fire(*which):
            with self.lock:
                if alive():
                    for k in which:
                        for m in kinds.get(k, ()):
                            self.trigger(m)

        def wait_for(state, seconds=None):
            end = None if seconds is None else time.perf_counter() + seconds
            while alive() and (end is None or time.perf_counter() < end):
                if down() == state:
                    return True
                time.sleep(0.001)
            return False
        try:
            if not wait_for(False, s.get("hold_threshold_ms", 200) / 1000):
                fire("hold")
                if wants_release and wait_for(False):
                    fire("release", "both")
                return
            fire("release", "both")
            if "double" not in kinds:
                return fire("tap")
            up, gap = time.perf_counter(), s.get("debounce_ms", 0) / 1000
            while wait_for(True, s.get("double_tap_ms", 250) / 1000 - (time.perf_counter() - up)):
                if time.perf_counter() - up >= gap:
                    fire("double")
                    if wants_release and wait_for(False):
                        fire("release", "both")
                    return
                if not wait_for(False, 0.5):      # a bounce, not a second tap
                    break
            fire("tap")
        finally:
            self._resolving.discard(key)

    def trigger(self, m, test_mode=False):
        with self.lock:
            if m["id"] in self.active:
                if not test_mode and mode_of(m) in ("toggle", "latch"):
                    self.stop_macro(m["id"])      # the second press ends it
                return
            if not (self.enabled or test_mode):
                return
            self.active.add(m["id"])
            run = Run(m, test_mode)
            self.runs.add(run)
        if self.on_fire and not test_mode:
            self.on_fire(m)
        if getattr(self.inputs, "fg_blocked", False) and self.on_blocked:
            self.on_blocked(self.inputs.fg_exe)
        threading.Thread(target=self._run_macro, args=(run, m, test_mode), daemon=True).start()

    def _halt(self, runs):
        with self.lock:
            for r in runs:
                r.stop.set()
                for k in list(r.down):
                    self._release(k)
                r.down.clear()
        return len(runs)

    def stop_all(self):
        """Stop everything and release held keys. Once this returns no stopped macro can press anything."""
        with self.lock:
            self._stops += 1
            self.latched.clear()
            self.sticks.halt()
            self.flick.halt()
            return self._halt([r for r in self.runs if not r.stop.is_set()])

    def stop_macro(self, mid):
        with self.lock:
            self._halt([r for r in self.runs if r.m["id"] == mid and not r.stop.is_set()])

    def _release(self, k):
        send_key(k, False)
        if getattr(self.inputs, "fg_blocked", False):
            self._lost.add(k)

    def recover_lost(self):
        """After an administrator window loses focus: repeat the key releases it swallowed."""
        with self.lock:
            if self._lost and not getattr(self.inputs, "fg_blocked", False):
                busy = set().union(*(r.down for r in self.runs))
                for k in self._lost - busy:
                    send_key(k, False)
                self._lost.clear()

    def _emit(self, run, what, fn, *args, key=None, down=None):
        """Send one input at its deadline and log how close it was. False once the run is stopped."""
        with self.lock:
            if run.stop.is_set():
                return False
            due, sent = run.clock.due, precision.now_ns()
            if key is not None and not down:
                run.down.discard(key)
                self._release(key)
            else:
                if key is not None:
                    run.down.add(key)
                fn(*args)
            done = precision.now_ns()
        run.clock.settle(sent)
        self.timing.add(run.m["name"], what, due, sent, done)
        return True

    def _key_event(self, run, k, down):
        return self._emit(run, f"{k} {'down' if down else 'up'}", send_key, k, down, key=k, down=down)

    def _held(self, m, test_mode):
        return (not test_mode) and all(self.inputs.is_held(h) for h in
                                       (full_hotkey(m, self.store.data["settings"]) or ["?"]))

    def _run_steps(self, run, m, steps):
        """Play steps on the run's timeline. False as soon as the run is stopped."""
        dv = self.store.data["delay_vars"]
        var = self.store.data["settings"].get("humanize_variance_percent", 8) / 100.0
        clock = run.clock
        for s in list(steps):
            if run.stop.is_set():
                return False
            t, ok = s["type"], True
            if t in ("press", "release"):
                ok = self._key_event(run, self._key(m, s["key"]), t == "press")
            elif t == "tap":
                k = self._key(m, s["key"])
                ok = self._key_event(run, k, True) and clock.wait(s.get("hold_ms", 10)) and \
                    self._key_event(run, k, False)
            elif t in ("delay", "delay_var"):
                ms = s["ms"] if t == "delay" else dv.get(s["var"], s.get("default_ms", 0))
                if m.get("humanize") and ms > 0:
                    ms = max(0, ms * (1 + random.uniform(-var, var)))
                ok = clock.wait(ms)
            elif t == "text":
                for u in text_units(s.get("text", "")):
                    if not (self._emit(run, "text", send_char, u) and clock.wait(4)):
                        return False
            elif t == "mouse_move":
                ok = self._emit(run, "mouse move", mouse_move, s.get("x", 0), s.get("y", 0))
            elif t == "scroll":
                ok = self._emit(run, "scroll", mouse_scroll, s.get("clicks", 1))
            elif t in ("launch", "open_url", "window", "layout", "clip"):
                ok = self._desktop_step(run, m, s)
            if not ok:
                return False
        return True

    def _desktop_step(self, run, m, s):
        """Windows and clipboard steps. They can be slow, so they run without the input lock."""
        import desktop
        t = s["type"]
        try:
            if t == "launch":
                desktop.launch_or_focus(s.get("path", ""), s.get("args", ""))
            elif t == "open_url":
                desktop.open_url(s.get("url", ""))
            elif t == "window":
                desktop.move_window(s.get("do", "left"))
            elif t == "layout":
                l = next((x for x in self.store.data.get("window_layouts", []) if x["name"] == s.get("name")), None)
                if l:
                    desktop.apply_layout(l["windows"])
            elif t == "clip":
                old = desktop.get_text()
                if old:
                    new = desktop.transform(old, s.get("do", "plain"))
                    desktop.set_text(new, private=True)
                    try:
                        run.clock.restart()
                        for k, d in (("ctrl", True), ("v", True), ("v", False), ("ctrl", False)):
                            if not (self._key_event(run, k, d) and run.clock.wait(10)):
                                return False
                        run.clock.wait(200)      # the app reads the clipboard a moment later
                    finally:
                        if new != old:
                            desktop.set_text(old, private=True)
        except Exception as ex:
            self.log(f"{m['name']}: {ex}")
        if run.stop.is_set():
            return False
        run.clock.restart()
        return True

    def _run_flow(self, run, m, blocks, nums, depth=0):
        """Play flow blocks. False when stopped (by the player or by a Stop block)."""
        if depth > 2 * logic.MAX_DEPTH:
            self.log(f"{m['name']}: blocks are nested too deep")
            return False

        def true(c):
            if (c or {}).get("k") == "pixel":
                return self._pixel_is(run, c)
            return logic.test_cond(c, nums, self.inputs.is_held, self.inputs.fg_exe)
        for b in list(blocks or []):
            k = b.get("b")
            if run.stop.is_set() or k == "stop":
                return False
            ok = True
            if k == "clip":
                x = self.store.get(b.get("macro"))
                if x:
                    ok = self._run_clip(run, x, nums, depth)
            elif k == "tap":
                ok = self._run_steps(run, m, [{"type": "tap", "key": b["key"], "hold_ms": b.get("hold_ms", 10)}])
            elif k == "wait":
                ok = run.clock.wait(b.get("ms", 0))
            elif k == "until":
                end = time.perf_counter() + b.get("ms", 1000) / 1000
                while not true(b.get("cond")) and time.perf_counter() < end:
                    if run.stop.wait(1):
                        return False
                run.clock.restart()      # real time decided how long that took
            elif k == "set":
                v = b.get("value", 0)
                nums[b.get("var")] = v if b.get("op") == "set" else nums.get(b.get("var"), 0) + v
            elif k == "if":
                ok = self._run_flow(run, m, b.get("body") if true(b.get("cond")) else b.get("other"), nums, depth + 1)
            elif k == "repeat":
                how, n = b.get("how", "times"), 0
                while not run.stop.is_set():
                    if how == "times":
                        go = n < b.get("n", 1)
                    elif how == "held":
                        go = n < 2 if run.test else self._held(run.m, False)
                    else:
                        go = true(b.get("cond"))
                    if not go:
                        break
                    due = run.clock.due
                    if not self._run_flow(run, m, b.get("body"), nums, depth + 1):
                        return False
                    if run.clock.due - due < 1_000_000 and not run.clock.wait(1):
                        return False
                    n += 1
            if not ok:
                return False
        return not run.stop.is_set()

    def _pixel_is(self, run, c):
        """Screen colors are for desktop apps only, and are read at most ten times a second, so they can't be used to
        react to a game."""
        wait = 100 - (time.perf_counter() - self._pixel_at) * 1000
        if wait > 0 and run.stop.wait(wait):
            return False
        self._pixel_at = time.perf_counter()
        p = profile_of(self.store.data, run.m.get("profile")) or {}
        exe = (self.inputs.fg_exe or "").lower()
        ok = self._mod("screen") and p.get("kind") == "app" and exe in [e.lower() for e in p.get("exes") or []] and \
            exe not in self.rules and p["id"] in active_now(self.store.data, self.inputs) and not fills_screen()
        run.clock.restart()
        if not ok:
            self.log(f"{run.m['name']}: screen colors only work in a desktop app's own macros, in a normal window")
            run.stop.wait(400)
            run.clock.restart()
            return False
        return logic.color_near(pixel(c.get("x", 0), c.get("y", 0)), c.get("color"), c.get("tol", 20))

    def _mod(self, name):
        return bool((self.store.data["settings"].get("mods") or {}).get(name))

    def _run_script(self, run, m, depth=0):
        import script
        if not self._mod("script"):
            self.log(f"{m['name']}: scripts are switched off in Settings")
            return False
        if not script.available():
            self.log(f"{m['name']}: the script part is missing from this copy")
            return False

        def key(name):
            k = self._key(m, str(name).lower())
            if k not in KEYS and k not in MOUSE:
                raise ValueError(f"there is no key called {str(name)[:30]}")
            return k

        def num(v, hi=600000):
            v = float(v)
            if not 0 <= v <= hi:
                raise ValueError("that time is out of range")
            return v

        def send(name, down):
            # the timeline moves on a little with every input, so a script can't flood the system
            return self._key_event(run, key(name), down) and run.clock.wait(1)

        def tap(name, ms=10):
            k = key(name)
            return self._key_event(run, k, True) and run.clock.wait(max(1, num(ms))) and \
                self._key_event(run, k, False) and run.clock.wait(1)

        def write(text):
            return self._run_steps(run, m, [{"type": "text", "text": str(text)[:2000]}]) and run.clock.wait(1)

        def play(name):
            x = next((x for x in self.store.data["macros"] if x["name"] == name), None)
            if not x:
                raise ValueError(f"there is no macro called {str(name)[:40]}")
            return self._run_clip(run, x, {}, depth + 4) and run.clock.wait(1)

        def log(text):
            run.stop.wait(20)
            run.clock.restart()
            self.log(f"{m['name']}: {str(text)[:200]}")

        def stick(axis):
            if axis not in ("lx", "ly", "rx", "ry"):
                raise ValueError("stick takes lx, ly, rx or ry")
            return float(getattr(self.inputs, axis))
        try:
            return script.run(m.get("script", ""), {
                "press": lambda k: send(k, True), "release": lambda k: send(k, False), "tap": tap,
                "wait": lambda ms: run.clock.wait(max(1, num(ms))), "write": write, "play": play,
                "held": lambda k: bool(self.inputs.is_held(str(k))), "app": lambda: self.inputs.fg_exe or "",
                "stick": stick, "log": log}, run.stop.is_set)
        except script.ScriptError as ex:
            self.log(f"{m['name']}: {ex}")
            return False

    def _run_clip(self, run, x, nums, depth):
        if x["type"] == "script":
            return self._run_script(run, x, depth) if depth <= 2 * logic.MAX_DEPTH else False
        if x["type"] == "flow":
            return self._run_flow(run, x, x.get("flow"), nums, depth + 4)
        if x["type"] == "conditional":
            dz = self.store.data["settings"].get("stick_deadzone", 0.35)
            x = self.store.get(x.get("left" if self.inputs.stick_x < -dz else "right"))
            if not x or x["type"] in ("conditional", "flow", "script"):
                return True
        before = set(run.down)
        for sk, _ in logic.lanes_of(x):
            if not self._run_steps(run, x, x.get(sk) or []):
                return False
        for k in list(run.down - before):      # a clip never leaves keys down for the next block
            if not self._key_event(run, k, False):
                return False
        return True

    def _one_action(self, run, m, test_mode):
        """"One action per press": each press of the hotkey does the next single thing in the macro."""
        acts = logic.actions_of(m)
        if not acts:
            return self.log(f"{m['name']} can't run in one action per press mode")
        i, t = self._seq.get(m["id"], (0, 0.0))
        now = time.perf_counter()
        i = 0 if now - t > 3 or i >= len(acts) else i
        self._seq[m["id"]] = (i + 1, now)
        kind, v = acts[i]
        self.log(f"{m['name']}: action {i + 1} of {len(acts)}")
        if kind == "key":
            k = self._key(m, v)
            if self._key_event(run, k, True):
                run.stop.wait(50 if test_mode else 20)
                while self._held(m, test_mode) and not run.stop.wait(2):
                    pass
                run.clock.restart()
                self._key_event(run, k, False)
        elif kind == "char":
            self._run_steps(run, m, [{"type": "text", "text": v}])
        else:
            self._run_steps(run, m, [v])

    def _run_stage(self, run, m, steps, repeat, test_mode):
        loops = 0
        while True:
            due = run.clock.due
            if not self._run_steps(run, m, steps):
                return False
            if not repeat or not (loops < 2 if test_mode else repeat == "forever" or self._held(m, False)):
                return True
            # Loops back-to-back; any gap comes from the macro's own trailing delay step.
            if run.clock.due - due < 1_000_000 and not run.clock.wait(1):
                return False
            loops += 1

    def _run_macro(self, run, m, test_mode):
        try:
            with precision.realtime_thread():
                run.clock.restart()
                self._play(run, m, test_mode)
        finally:
            with self.lock:
                for k in list(run.down):
                    self._release(k)
                run.down.clear()
                self.runs.discard(run)
                self.active.discard(m["id"])

    def _play(self, run, m, test_mode):
        if (profile_of(self.store.data, m.get("profile")) or {}).get("one_action"):
            return self._one_action(run, m, test_mode)
        if m["type"] == "flow":
            self.log(f"Running {m['name']}")
            self._run_flow(run, m, m.get("flow"), {})
            return
        if m["type"] == "script":
            self.log(f"Running {m['name']}")
            self._run_script(run, m)
            return
        if m["type"] == "conditional":
            dz = self.store.data["settings"].get("stick_deadzone", 0.35)
            side = "left" if self.inputs.stick_x < -dz else "right"
            target = self.store.get(m.get(side))
            self.log(f"{m['name']}: stick {self.inputs.stick_x:+.2f} → {side}")
            if target:
                self._run_stage(run, target, target.get("stage1", []), False, test_mode)
            return
        self.log(f"Running {m['name']}")
        mode = mode_of(m)
        steps = m.get("stage1") or []
        if mode == "latch":
            if self._run_steps(run, m, steps):
                run.stop.wait(1000 if test_mode else None)
            return
        if mode == "sequence":
            if not self._run_steps(run, m, steps):
                return
            loops = 0
            while (loops < 2) if test_mode else self._held(m, False):
                due = run.clock.due
                if m.get("hold_steps") and not self._run_steps(run, m, m["hold_steps"]):
                    return
                if run.clock.due - due < 1_000_000:
                    if run.stop.wait(1):
                        return
                    run.clock.restart()
                loops += 1
            if not m.get("hold_steps"):
                run.clock.restart()      # the release lane starts when the player lets go
            self._run_steps(run, m, m.get("release_steps") or [])
            return
        if not self._run_stage(run, m, steps, "forever" if mode == "toggle" else m.get("stage1_repeat_while_held"),
                               test_mode):
            return
        if m["type"] != "staged" or not m.get("stage2"):
            return
        go = self._held(m, test_mode) or test_mode
        if not go:
            window = self.store.data["settings"].get("stage2_window_ms", 100)
            end = time.perf_counter() + window / 1000
            while time.perf_counter() < end:
                if self._held(m, False):
                    go = True
                    break
                if run.stop.wait(1):
                    return
            run.clock.restart()      # the player decides when stage 2 starts
        if go:
            self._run_stage(run, m, m["stage2"], m.get("stage2_repeat_while_held"), test_mode)


class StickKeys:
    """Plays keys from a controller stick while a context that asks for it is active."""

    def __init__(self, ex):
        self.ex, self.down, self.state, self.muted = ex, set(), {}, False
        self._thread = None

    def wanted(self):
        ex = self.ex
        if not ex.enabled or ex.suspended or ex.capturing:
            return None
        act = active_now(ex.store.data, ex.inputs)
        ps = [p for p in ex.store.data.get("profiles", []) if p["id"] in act and (p.get("stick") or {}).get("on")]
        return max(ps, key=scope_rank)["stick"] if ps else None

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def tick(self, cfg, t_ms):
        """One step: press and release whatever changed."""
        i = self.ex.inputs
        with self.ex.lock:
            want = set()
            if cfg:
                right = cfg.get("stick") == "right"
                x, y = (i.rx, i.ry) if right else (i.lx, i.ly)
                want = logic.stick_keys(cfg, x, y, t_ms, self.state)
                if self.muted:       # after a stop: wait until the stick is let go
                    self.muted = bool(self.state)
                    want = set()
            else:
                self.state.clear()
            for k in self.down - want:
                self.ex._release(k)
            for k in want - self.down:
                send_key(k, True)
            self.down = want

    def halt(self):
        with self.ex.lock:
            self.muted = self.muted or bool(self.state)
            for k in self.down:
                self.ex._release(k)
            self.down = set()

    def _run(self):
        nxt, cfg = 0.0, None
        while True:
            now = time.perf_counter()
            if now >= nxt:
                nxt, cfg = now + 0.05, self.wanted()
            if cfg or self.down:
                if not self.ex.enabled or self.ex.suspended or self.ex.capturing:
                    cfg = None
                self.tick(cfg, now * 1000)
                time.sleep(0.003)
            else:
                self.muted = False
                self.state.clear()
                time.sleep(0.05)


class FlickStick:
    """Turns the camera with the right stick, in games that ask for it."""

    def __init__(self, ex):
        self.ex, self.state, self.muted, self._thread = ex, logic.Flick(), False, None

    def wanted(self):
        ex = self.ex
        if not ex.enabled or ex.suspended or ex.capturing or not ex._mod("flick"):
            return None
        if ex.rules.get((ex.inputs.fg_exe or "").lower()) == "banned":
            return None
        act = active_now(ex.store.data, ex.inputs)
        ps = [p for p in ex.store.data.get("profiles", []) if p["id"] in act and scope_rank(p) and
              (p.get("flick") or {}).get("on")]
        return max(ps, key=scope_rank)["flick"] if ps else None

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def tick(self, cfg, t_ms):
        i = self.ex.inputs
        with self.ex.lock:
            if self.muted:        # after a stop: wait until the stick is let go
                self.muted = i.rx * i.rx + i.ry * i.ry > 0.04
                return
            n = self.state.tick(i.rx, i.ry, t_ms, cfg)
            if n:
                mouse_turn(n)

    def halt(self):
        with self.ex.lock:
            i = self.ex.inputs
            self.state = logic.Flick()
            self.muted = getattr(i, "rx", 0) ** 2 + getattr(i, "ry", 0) ** 2 > 0.04

    def _run(self):
        nxt, cfg = 0.0, None
        while True:
            now = time.perf_counter()
            if now >= nxt:
                new = self.wanted()
                if new and not cfg:
                    self.halt()       # never turn because the stick was already out when the game came up
                nxt, cfg = now + 0.05, new
            if cfg and self.ex.enabled and not self.ex.suspended and not self.ex.capturing:
                self.tick(cfg, now * 1000)
                time.sleep(0.004)
            else:
                cfg = None
                time.sleep(0.05)


# ---------------------------------------------------------------- analysis helpers
def hotkey_conflicts(data):
    """{macro_id: [other macro names]} for enabled macros sharing the same hotkey in overlapping profiles."""
    profs = {p["id"]: p for p in data.get("profiles", [])}

    def overlap(a, b):
        pa, pb = profs.get(a, {}), profs.get(b, {})
        if a == b:
            return True
        ra, rb = scope_rank(pa), scope_rank(pb)
        if ra != rb:                    # the more specific one always wins
            return False
        if not pa.get("exes") or not pb.get("exes"):
            return True
        return bool({e.lower() for e in pa["exes"]} & {e.lower() for e in pb["exes"]})
    out = {}
    s = data.get("settings", {})
    ms = [m for m in data["macros"] if m.get("enabled") and m.get("hotkey")]
    for i, a in enumerate(ms):
        for b in ms[i + 1:]:
            ta, tb = trigger_of(a), trigger_of(b)
            if sorted(a["hotkey"]) == sorted(b["hotkey"]) and layer_of(a, s) == layer_of(b, s) and \
                    triggers_clash(ta, tb) and overlap(a.get("profile"), b.get("profile")):
                out.setdefault(a["id"], []).append(b["name"])
                out.setdefault(b["id"], []).append(a["name"])
    return out


TICK_MS = 1000 / 120


def timing_check(data, m, budget_ms=5000):
    """Play a macro's timing without sending any input and measure how far each input lands from where it
    should. Returns a dict of stats (all in ms)."""
    if m.get("type") in ("flow", "script"):
        return None
    if m.get("type") == "conditional":
        m = next((x for x in data["macros"] if x["id"] == (m.get("right") or m.get("left"))), None)
        if not m:
            return None
    dv = data["delay_vars"]
    steps = list(m.get("stage1") or [])
    if m.get("type") == "staged":
        steps += list(m.get("stage2") or [])
    if m.get("type") == "sequence":
        steps += list(m.get("hold_steps") or []) + list(m.get("release_steps") or [])
    plan, t = [], 0.0          # the wait before each input, in ms
    gap = 0.0

    def mark():
        nonlocal gap
        plan.append(gap)
        gap = 0.0
    for s in steps:
        ty = s["type"]
        if ty in ("press", "release", "mouse_move", "scroll"):
            mark()
        elif ty == "tap":
            mark()
            gap += s.get("hold_ms", 10)
            t += s.get("hold_ms", 10)
            mark()
        elif ty == "text":
            for _ in text_units(s.get("text", "")):
                mark()
                gap += 4
                t += 4
        elif ty in ("delay", "delay_var"):
            ms = s["ms"] if ty == "delay" else dv.get(s["var"], s.get("default_ms", 0))
            gap += ms
            t += ms
    if not plan:
        return None
    runs = max(3, min(30, int(budget_ms / max(t, 1))))
    errors = []
    with precision.realtime_thread():
        for _ in range(runs):
            clock = precision.Clock()
            for ms in plan:
                clock.wait(ms)
                at = precision.now_ns()
                errors.append((at - clock.due) / 1e6)
                clock.settle(at)
            time.sleep(0.02)
    res = precision.summarize(errors)
    res.update(runs=runs, inputs=res["count"], length=t)
    return res


LOOPBACK_TAG = 0x0C10C4
LOOPBACK_VK = 0x87        # F24: no keyboard has it, and the hook swallows it before any app sees it


def loopback_check(count=100):
    """Send F24 to ourselves and time how long each press takes to come back through a low-level keyboard hook.
    Returns precision.Events (due = just before sending, sent = when Windows delivered it), or None if Windows
    refused the hook or dropped the presses (for example while an administrator window is in front)."""
    out, state = [], {}
    LRESULT = ctypes.c_ssize_t
    PROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)

    class KBDLL(ctypes.Structure):
        _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD), ("time", wt.DWORD),
                    ("extra", ULONG_PTR)]
    u = ctypes.WinDLL("user32", use_last_error=True)      # own copy: separate argtypes
    u.SetWindowsHookExW.restype = wt.HANDLE
    u.SetWindowsHookExW.argtypes = (ctypes.c_int, PROC, wt.HINSTANCE, wt.DWORD)
    u.CallNextHookEx.restype = LRESULT
    u.CallNextHookEx.argtypes = (wt.HANDLE, ctypes.c_int, wt.WPARAM, wt.LPARAM)
    u.UnhookWindowsHookEx.argtypes = (wt.HANDLE,)
    u.PostThreadMessageW.argtypes = (wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM)
    got, ready, info = threading.Event(), threading.Event(), {}

    def hook(code, wp, lp):
        if code == 0:
            k = ctypes.cast(lp, ctypes.POINTER(KBDLL)).contents
            if k.extra == LOOPBACK_TAG and k.vkCode == LOOPBACK_VK:
                state["back"] = precision.now_ns()
                got.set()
                return 1
        return u.CallNextHookEx(None, code, wp, lp)
    proc = PROC(hook)

    def listen():
        info["tid"] = kernel32.GetCurrentThreadId()
        msg = wt.MSG()
        u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)      # make sure this thread has a message queue
        info["hook"] = u.SetWindowsHookExW(13, proc, None, 0)
        ready.set()
        if not info["hook"]:
            return
        with precision.realtime_thread():
            while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
        u.UnhookWindowsHookEx(info["hook"])
    th = threading.Thread(target=listen, daemon=True)
    th.start()
    ready.wait(2)
    if not info.get("hook"):
        return None
    try:
        with precision.realtime_thread():
            for i in range(count * 2):
                inp = INPUT()
                inp.type = 1
                inp.u.ki.wVk = LOOPBACK_VK
                inp.u.ki.dwFlags = KEYEVENTF_KEYUP if i % 2 else 0
                inp.u.ki.dwExtraInfo = LOOPBACK_TAG
                got.clear()
                t = precision.now_ns()
                _send(inp)
                done = precision.now_ns()
                if not got.wait(0.25):
                    return None
                out.append(precision.Event("Delivery check", "F24 up" if i % 2 else "F24 down", t, state["back"], done))
                time.sleep(0.004)
    finally:
        u.PostThreadMessageW(info["tid"], 0x12, 0, 0)         # WM_QUIT
        th.join(1)
    return out


def short_taps(steps, dv, min_ms=TICK_MS):
    """Indices of release steps whose key was held shorter than min_ms."""
    t, opened, out = 0.0, {}, []
    for i, s in enumerate(steps):
        ty = s["type"]
        if ty == "press":
            opened.setdefault(s["key"], t)
        elif ty == "release" and s["key"] in opened:
            if t - opened.pop(s["key"]) < min_ms - 0.02:
                out.append(i)
        elif ty == "delay":
            t += s.get("ms", 0)
        elif ty == "delay_var":
            t += dv.get(s.get("var"), s.get("default_ms", 0))
    return out


def fix_short_taps(steps, dv, target_ms=9, min_ms=TICK_MS):
    """Insert a wait before each too-short release so the key is held at least target_ms."""
    n = 0
    while True:
        idx = short_taps(steps, dv, min_ms)
        if not idx:
            return n
        i = idx[0]
        t, opened = 0.0, {}
        for j, s in enumerate(steps[:i]):
            if s["type"] == "press":
                opened.setdefault(s["key"], t)
            elif s["type"] == "release":
                opened.pop(s["key"], None)
            elif s["type"] == "delay":
                t += s.get("ms", 0)
            elif s["type"] == "delay_var":
                t += dv.get(s.get("var"), s.get("default_ms", 0))
        held = t - opened.get(steps[i]["key"], t)
        steps.insert(i, {"type": "delay", "ms": int(round(target_ms - held))})
        n += 1
