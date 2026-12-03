"""One-way export of a macro to an AutoHotkey v2 script."""
import re
import logic

NAMES = {"esc": "Escape", "enter": "Enter", "space": "Space", "tab": "Tab", "backspace": "Backspace", "capslock": "CapsLock",
         "shift": "Shift", "ctrl": "Ctrl", "alt": "Alt", "win": "LWin", "up": "Up", "down": "Down", "left": "Left",
         "right": "Right", "insert": "Insert", "delete": "Delete", "home": "Home", "end": "End", "pageup": "PgUp",
         "pagedown": "PgDn", "minus": "-", "equals": "=", "lbracket": "[", "rbracket": "]", "semicolon": ";", "quote": "'",
         "backtick": "`", "backslash": "\\", "comma": ",", "period": ".", "slash": "/", "mouse_left": "LButton",
         "mouse_right": "RButton", "mouse_middle": "MButton", "mouse4": "XButton1", "mouse5": "XButton2"}
MODS = {"ctrl": "^", "shift": "+", "alt": "!", "win": "#"}


def key(k):
    # a macro file can hold any text as a key name, and it must never become script code
    if not isinstance(k, str) or not (k in NAMES or re.fullmatch(r"[a-z0-9_]{1,20}|[!-~]", k)):
        raise ValueError(f"This macro has a key Overclutch doesn't know: {str(k)[:20]!r}")
    if k in NAMES:
        return NAMES[k]
    if k.startswith("num") and k[3:].isdigit():
        return "Numpad" + k[3:]
    return k.upper() if len(k) > 1 else k


def quote(t):
    t = str(t).replace("`", "``").replace('"', '`"').replace("\r", "").replace("\n", "`n").replace("\t", "`t")
    return f'"{t}"'


def hotkey(hk):
    """(hotkey text, the key to watch), or None when it can't be written (controller buttons, three plain keys)."""
    if not hk or any(k.startswith("gamepad_") for k in hk):
        return None
    pre = "".join(MODS[k] for k in hk if k in MODS)
    rest = [k for k in hk if k not in MODS]
    esc = lambda k: {";": "`;", "`": "``"}.get(key(k), key(k))
    if not rest:
        return ("*" + key(hk[0]), key(hk[0])) if len(hk) == 1 else None
    if len(rest) == 1:
        return (pre or "*") + esc(rest[0]), key(rest[0])
    return (f"{esc(rest[0])} & {esc(rest[1])}", key(rest[1])) if len(rest) == 2 and not pre else None


def lines(steps, dv, mp, pad="    "):
    out = []
    for s in steps:
        t = s["type"]
        k = key(mp.get(s["key"], s["key"])) if "key" in s else ""

        def send(how):
            return "Send " + quote("{" + k + " " + how + "}")
        if t in ("press", "release"):
            out.append(send("down" if t == "press" else "up"))
        elif t == "tap":
            out += [send("down"), f"Sleep {s.get('hold_ms', 10):g}", send("up")]
        elif t in ("delay", "delay_var"):
            out.append(f"Sleep {logic.wait_ms(s, dv):g}")
        elif t == "text":
            out.append("SendText " + quote(s.get("text", "")))
        elif t == "mouse_move":
            out.append(f"MouseMove {int(s.get('x', 0))}, {int(s.get('y', 0))}, 0")
        elif t == "scroll":
            n = int(s.get("clicks", 1))
            out.append("Send " + quote("{%s %d}" % ("WheelUp" if n > 0 else "WheelDown", abs(n))))
        elif t == "open_url":
            out.append("Run " + quote(s.get("url", "")))
        elif t == "launch":
            out.append("Run " + quote(s.get("path", "")))
        else:
            out.append("; a step was not exported")
    return [pad + x for x in out]


def export(m, data):
    """(script, notes). Raises ValueError for macro types that have no AutoHotkey form here, and for damaged macros."""
    try:
        return _export(m, data)
    except (TypeError, KeyError, AttributeError, OverflowError):
        raise ValueError("This macro is damaged and can't be exported")


def _export(m, data):
    mode = logic.mode_of(m)
    if mode in ("conditional", "flow", "script"):
        raise ValueError("Flows, scripts and stick pickers can't be exported to AutoHotkey")
    p = next((x for x in data["profiles"] if x["id"] == m.get("profile")), {})
    mp, dv, notes = p.get("mappings") or {}, data["delay_vars"], []
    hk = hotkey(logic.full_hotkey(m, data["settings"]))
    if not hk:
        notes.append("This hotkey has no AutoHotkey form, so F12 is used instead")
        hk = ("*F12", "F12")
    if mode == "staged":
        notes.append("Stage 2 plays only if you keep holding")
    if logic.trigger_of(m) != "press":
        notes.append("Runs on press. The trigger type was not exported")

    def get(sk):
        return lines(m.get(sk) or [], dv, mp, "        ")
    held = f'GetKeyState({quote(hk[1])}, "P")'
    if mode == "toggle":
        body = ["    static on := false", "    on := !on", "    while on {", *get("stage1"), "        Sleep 1", "    }"]
    elif mode == "latch":
        keys = list(dict.fromkeys(s["key"] for s in m.get("stage1") or [] if s["type"] == "press"))
        body = ["    static on := false", "    on := !on", "    if on {", *get("stage1"), "    } else {",
                *lines([{"type": "release", "key": k} for k in keys], dv, mp, "        "), "    }"]
    elif mode == "hold":
        body = [f"    while {held} {{", *get("stage1"), "        Sleep 1", "    }"]
    elif mode == "sequence":
        body = [*lines(m.get("stage1") or [], dv, mp), f"    while {held} {{", *get("hold_steps"), "        Sleep 1",
                "    }", *lines(m.get("release_steps") or [], dv, mp)]
    else:
        body = lines(m.get("stage1") or [], dv, mp)
        if mode == "staged":
            body += [f"    if {held} {{", *get("stage2"), "    }"]
    head = ["#Requires AutoHotkey v2.0", "#SingleInstance Force"]
    if mode in ("toggle", "latch"):
        head.append("#MaxThreadsPerHotkey 2")
    head += ['SendMode "Event"', "SetKeyDelay -1, -1",
             f"; {' '.join(m['name'].split())} (exported from Overclutch, waits are less exact here)",
             *[f"; {n}" for n in notes]]
    exes = p.get("exes") or []
    if exes:
        head.append("#HotIf " + " or ".join(f"WinActive({quote('ahk_exe ' + e)})" for e in exes))
    return "\n".join(head + ["", hk[0] + ":: {", *body, "}"] + (["#HotIf"] if exes else [])) + "\n", notes
