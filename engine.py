"""Input/output engine: XInput controller + keyboard/mouse polling, SendInput output, foreground-app
detection for game profiles, a recorder, and macro execution with staged / repeat semantics."""
import ctypes, ctypes.wintypes as wt, threading, time, random, os

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
winmm = ctypes.WinDLL("winmm")
winmm.timeBeginPeriod(1)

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


def send_text(text):
    for ch in text:
        for up in (False, True):
            inp = INPUT()
            inp.type = 1
            inp.u.ki.wScan = ord(ch)
            inp.u.ki.dwFlags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0)
            _send(inp)
        time.sleep(0.004)


def mouse_move(x, y):
    vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    vw, vh = max(1, user32.GetSystemMetrics(78)), max(1, user32.GetSystemMetrics(79))
    inp = INPUT()
    inp.type = 0
    inp.u.mi.dx = int((x - vx) * 65535 / max(1, vw - 1))
    inp.u.mi.dy = int((y - vy) * 65535 / max(1, vh - 1))
    inp.u.mi.dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
    _send(inp)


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


def precise_sleep(ms, cancel=None):
    end = time.perf_counter() + ms / 1000.0
    while True:
        rem = end - time.perf_counter()
        if rem <= 0 or (cancel and cancel.is_set()):
            return
        if rem > 0.002:
            time.sleep(rem - 0.0015)
        else:
            time.sleep(0)  # yield the GIL while spinning the last ~1.5 ms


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


def foreground_exe():
    return exe_of_window(user32.GetForegroundWindow())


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
        self.fg_exe = None
        self.on_press = []      # callbacks(name)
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
            self.stick_x = 0.0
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
        self.stick_x = g.sThumbLX / 32767.0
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
            if self.recording is not None or now - last_kb > 0.004:
                last_kb = now
                kb_names = {k for k, vk in POLL_VKS.items() if user32.GetAsyncKeyState(vk) & 0x8000}
            if now - last_fg > 0.25:
                last_fg = now
                try:
                    self.fg_exe = foreground_exe()
                except Exception:
                    pass
            names |= kb_names
            pressed, released = names - self.held, self.held - names
            self.held = names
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
def active_profiles(data, fg_exe):
    fg = (fg_exe or "").lower()
    act = set()
    for p in data.get("profiles", []):
        if not p.get("enabled", True):
            continue
        exes = [e.lower() for e in p.get("exes", [])]
        if not exes or fg in exes:
            act.add(p["id"])
    return act


def layer_of(m, settings):
    """'mod' for macros on the modifier layer (only when a modifier button is set), else 'base'."""
    return "mod" if m.get("layer") == "mod" and settings.get("modifier_key") else \
        ("off" if m.get("layer") == "mod" else "base")    # 'off': alternate macro but no modifier chosen yet


def trigger_of(m):
    """'press' (fire instantly, default), 'tap' (fire on a quick press) or 'hold' (fire once held long enough)."""
    t = m.get("trigger")
    return t if t in ("tap", "hold") else "press"


def full_hotkey(m, settings):
    """The buttons that must be held for the macro, including the modifier for alternate macros."""
    hk = list(m.get("hotkey") or [])
    mod = settings.get("modifier_key")
    if hk and m.get("layer") == "mod" and mod and mod not in hk:
        hk.insert(0, mod)
    return hk


def profile_of(data, pid):
    return next((p for p in data.get("profiles", []) if p["id"] == pid), None)


# ---------------------------------------------------------------- macro execution
class Executor:
    """Runs macros. Semantics:
    - Stage 1 runs (looping back-to-back while the hotkey is held if stage1_repeat_while_held).
    - Staged macros: if the hotkey is still held after stage 1, stage 2 runs; otherwise it waits
      `stage2_window_ms` (100 ms) for a second press. Stage 2 loops while held if flagged.
    - Conditional ("Both") macros pick the left/right variant from the left stick direction.
    - A macro already running ignores duplicate triggers.
    Macros only fire when their profile is active (its app is in front, or it has no apps = global)."""

    def __init__(self, store, inputs, log=print, on_toggle=None):
        self.store, self.inputs, self.log, self.on_toggle = store, inputs, log, on_toggle
        self.active = set()
        self.cancel = threading.Event()
        self.down_keys = set()
        self.enabled = True
        self.suspended = False   # e.g. while recording
        self.capturing = False   # while a key/hotkey is being assigned
        self._resolving = set()  # tap/hold decisions in progress
        inputs.on_press.append(self._on_press)

    def _key(self, m, action):
        p = profile_of(self.store.data, m.get("profile"))
        return (p or {}).get("mappings", {}).get(action, action)

    def set_enabled(self, v):
        self.enabled = v
        if not v:
            self.stop_all()
        if self.on_toggle:
            self.on_toggle(v)

    def _on_press(self, name):
        if self.capturing:      # the user is assigning a key in the app: don't fire macros or the master key
            return
        s = self.store.data["settings"]
        if name == s.get("master_toggle_key"):
            self.set_enabled(not self.enabled)
            self.log(f"Macros {'enabled' if self.enabled else 'paused'} (master key)")
            return
        if not self.enabled or self.suspended:
            return
        mod = s.get("modifier_key")
        if mod and name == mod:     # the modifier only switches layers; it never fires anything itself
            return
        want = "mod" if (mod and self.inputs.is_held(mod)) else "base"
        act = active_profiles(self.store.data, self.inputs.fg_exe)
        hits = []
        for m in self.store.data["macros"]:
            hk = m.get("hotkey") or []
            if m.get("enabled") and hk and name in hk and m.get("profile", "global") in act and \
                    layer_of(m, s) == want and all(self.inputs.is_held(h) or h == name for h in hk):
                hits.append(m)
        if not hits:
            return
        top = max(len(m["hotkey"]) for m in hits)     # a combo beats its own parts: LB+Left wins over plain Left
        hits = [m for m in hits if len(m["hotkey"]) == top]
        deferred = [m for m in hits if trigger_of(m) in ("tap", "hold")]
        for m in hits:
            if trigger_of(m) == "press":
                self.trigger(m)
        if deferred:
            key = tuple(sorted(m["id"] for m in deferred))
            if key not in self._resolving:
                self._resolving.add(key)
                threading.Thread(target=self._resolve_tap_hold, args=(deferred, key), daemon=True).start()

    def _resolve_tap_hold(self, deferred, key):
        """Let go before the hold time = tap; still holding when it runs out = hold."""
        try:
            limit = self.store.data["settings"].get("hold_threshold_ms", 200) / 1000.0
            ref = deferred[0]
            end = time.perf_counter() + limit
            kind = "hold"
            while time.perf_counter() < end:
                if not self._held(ref, False):
                    kind = "tap"
                    break
                time.sleep(0.001)
            if self.enabled and not self.suspended and not self.capturing:
                for m in deferred:
                    if trigger_of(m) == kind:
                        self.trigger(m)
        finally:
            self._resolving.discard(key)

    def trigger(self, m, test_mode=False):
        if m["id"] in self.active:
            return
        self.active.add(m["id"])
        threading.Thread(target=self._run_macro, args=(m, test_mode), daemon=True).start()

    def stop_all(self):
        self.cancel.set()
        for k in list(self.down_keys):
            send_key(k, False)
        self.down_keys.clear()
        time.sleep(0.02)
        self.cancel.clear()

    def _held(self, m, test_mode):
        return (not test_mode) and all(self.inputs.is_held(h) for h in
                                       (full_hotkey(m, self.store.data["settings"]) or ["?"]))

    def _run_steps(self, m, steps, mine):
        dv = self.store.data["delay_vars"]
        var = self.store.data["settings"].get("humanize_variance_percent", 8) / 100.0
        for s in steps:
            if self.cancel.is_set():
                return
            t = s["type"]
            if t in ("press", "release"):
                k = self._key(m, s["key"])
                send_key(k, t == "press")
                for ks in (self.down_keys, mine):
                    (ks.add if t == "press" else ks.discard)(k)
            elif t == "tap":
                k = self._key(m, s["key"])
                send_key(k, True)
                precise_sleep(s.get("hold_ms", 10), self.cancel)
                send_key(k, False)
            elif t in ("delay", "delay_var"):
                ms = s["ms"] if t == "delay" else dv.get(s["var"], s.get("default_ms", 0))
                if m.get("humanize") and ms > 0:
                    ms = max(0, ms * (1 + random.uniform(-var, var)))
                precise_sleep(ms, self.cancel)
            elif t == "text":
                send_text(s.get("text", ""))
            elif t == "mouse_move":
                mouse_move(s.get("x", 0), s.get("y", 0))
            elif t == "scroll":
                mouse_scroll(s.get("clicks", 1))

    def _run_stage(self, m, steps, repeat, test_mode, mine):
        self._run_steps(m, steps, mine)
        # Loops back-to-back; any gap comes from the macro's own trailing delay step.
        has_delay = any(s["type"] in ("delay", "delay_var", "tap") for s in steps)
        loops = 0
        while repeat and not self.cancel.is_set() and (self._held(m, test_mode) if not test_mode else loops < 2):
            if not has_delay:
                precise_sleep(1, self.cancel)
            self._run_steps(m, steps, mine)
            loops += 1

    def _run_macro(self, m, test_mode):
        mine = set()
        try:
            if m["type"] == "conditional":
                dz = self.store.data["settings"].get("stick_deadzone", 0.35)
                side = "left" if self.inputs.stick_x < -dz else "right"
                target = self.store.get(m.get(side))
                self.log(f"{m['name']}: stick {self.inputs.stick_x:+.2f} → {side}")
                if target:
                    self._run_stage(target, target.get("stage1", []), False, test_mode, mine)
                return
            self.log(f"Running {m['name']}")
            self._run_stage(m, m.get("stage1", []), m.get("stage1_repeat_while_held"), test_mode, mine)
            if m["type"] == "staged" and m.get("stage2") and not self.cancel.is_set():
                go = self._held(m, test_mode) or test_mode
                if not go:
                    window = self.store.data["settings"].get("stage2_window_ms", 100)
                    end = time.perf_counter() + window / 1000
                    while time.perf_counter() < end:
                        if self._held(m, False):
                            go = True
                            break
                        precise_sleep(1)
                if go:
                    self._run_stage(m, m["stage2"], m.get("stage2_repeat_while_held"), test_mode, mine)
        finally:
            for k in mine:
                send_key(k, False)
                self.down_keys.discard(k)
            self.active.discard(m["id"])


# ---------------------------------------------------------------- analysis helpers
def hotkey_conflicts(data):
    """{macro_id: [other macro names]} for enabled macros sharing the same hotkey in overlapping profiles."""
    profs = {p["id"]: p for p in data.get("profiles", [])}

    def overlap(a, b):
        pa, pb = profs.get(a, {}), profs.get(b, {})
        if a == b or not pa.get("exes") or not pb.get("exes"):
            return True
        return bool({e.lower() for e in pa["exes"]} & {e.lower() for e in pb["exes"]})
    out = {}
    s = data.get("settings", {})
    ms = [m for m in data["macros"] if m.get("enabled") and m.get("hotkey")]
    for i, a in enumerate(ms):
        for b in ms[i + 1:]:
            ta, tb = trigger_of(a), trigger_of(b)
            # tap + hold on one button is the point of the feature; anything else on the same button double-fires
            split = {ta, tb} == {"tap", "hold"}
            if sorted(a["hotkey"]) == sorted(b["hotkey"]) and layer_of(a, s) == layer_of(b, s) and not split and \
                    overlap(a.get("profile"), b.get("profile")):
                out.setdefault(a["id"], []).append(b["name"])
                out.setdefault(b["id"], []).append(a["name"])
    return out


TICK_MS = 1000 / 120


def timing_check(data, m, budget_ms=5000):
    """Play a macro's timing without sending any input and measure how far each input lands from where it
    should. Returns a dict of stats (all in ms)."""
    if m.get("type") == "conditional":
        m = next((x for x in data["macros"] if x["id"] == (m.get("right") or m.get("left"))), None)
        if not m:
            return None
    dv = data["delay_vars"]
    steps = list(m.get("stage1") or [])
    if m.get("type") == "staged":
        steps += list(m.get("stage2") or [])
    planned, t = [], 0.0
    for s in steps:
        ty = s["type"]
        if ty in ("press", "release", "text", "mouse_move", "scroll"):
            planned.append(t)
        elif ty == "tap":
            planned.append(t)
            t += s.get("hold_ms", 10)
            planned.append(t)
        elif ty in ("delay", "delay_var"):
            t += s["ms"] if ty == "delay" else dv.get(s["var"], s.get("default_ms", 0))
    if not planned:
        return None
    runs = max(3, min(30, int(budget_ms / max(t, 1))))
    errors = []
    for _ in range(runs):
        t0 = time.perf_counter()
        actual = []
        for s in steps:
            ty = s["type"]
            if ty in ("press", "release", "text", "mouse_move", "scroll"):
                actual.append((time.perf_counter() - t0) * 1000)
            elif ty == "tap":
                actual.append((time.perf_counter() - t0) * 1000)
                precise_sleep(s.get("hold_ms", 10))
                actual.append((time.perf_counter() - t0) * 1000)
            elif ty in ("delay", "delay_var"):
                precise_sleep(s["ms"] if ty == "delay" else dv.get(s["var"], s.get("default_ms", 0)))
        errors += [abs(a - p) for a, p in zip(actual, planned)]
        time.sleep(0.02)
    errors.sort()
    return {"runs": runs, "inputs": len(errors), "avg": sum(errors) / len(errors),
            "p99": errors[min(len(errors) - 1, int(len(errors) * 0.99))], "worst": errors[-1],
            "within_1ms": sum(e <= 1.0 for e in errors) / len(errors), "length": t}


def short_taps(steps, dv, min_ms=TICK_MS):
    """Indices of release steps whose key was held shorter than min_ms."""
    t, opened, out = 0.0, {}, []
    for i, s in enumerate(steps):
        ty = s["type"]
        if ty == "press":
            opened.setdefault(s["key"], t)
        elif ty == "release" and s["key"] in opened:
            if t - opened.pop(s["key"]) < min_ms:
                out.append(i)
        elif ty == "delay":
            t += s.get("ms", 0)
        elif ty == "delay_var":
            t += dv.get(s.get("var"), s.get("default_ms", 0))
    return out


def fix_short_taps(steps, dv, target_ms=9):
    """Insert a wait before each too-short release so the key is held at least target_ms."""
    n = 0
    while True:
        idx = short_taps(steps, dv)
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
