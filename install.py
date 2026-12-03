"""Installer and uninstaller. The same program, named Overclutch-Setup.exe, installs itself for the current user (no
administrator rights): a fixed folder, Start menu and desktop shortcuts, and an entry in Windows' list of apps."""
import ctypes, ctypes.wintypes as wt, os, shutil, struct, subprocess, sys, tkinter as tk, winreg
import tray
import widgets as W
from widgets import BG, TEXT, MUTED, DIM, DANGER, F, px, label, Btn, Toggle

APP = "Overclutch"
UNINSTALL = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP}"


def folder():
    return os.path.join(os.environ["LOCALAPPDATA"], "Programs", APP)


def exe():
    return os.path.join(folder(), APP + ".exe")


def is_setup():
    return bool(getattr(sys, "frozen", False)) and "setup" in os.path.basename(sys.executable).lower()


# ---------------------------------------------------------------- shortcuts
def known_folder(csidl):
    buf = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf)
    return buf.value


def links():
    """(Start menu, desktop)"""
    return os.path.join(known_folder(0x02), APP + ".lnk"), os.path.join(known_folder(0x10), APP + ".lnk")


def _guid(s):
    a, b, c, d, e = s.split("-")
    return struct.pack("<IHH", int(a, 16), int(b, 16), int(c, 16)) + bytes.fromhex(d + e)


def _call(obj, n, *args, types=()):
    vt = ctypes.cast(ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    r = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(vt[n])(obj, *args)
    if r < 0:
        raise OSError(f"Windows refused ({r & 0xFFFFFFFF:08x})")


def make_link(path, target):
    ole = ctypes.windll.ole32
    ole.CoInitialize(None)
    S, P = ctypes.c_wchar_p, ctypes.c_void_p
    link, file = P(), P()
    if ole.CoCreateInstance(_guid("00021401-0000-0000-C000-000000000046"), None, 1,
                            _guid("000214F9-0000-0000-C000-000000000046"), ctypes.byref(link)):
        raise OSError("Windows couldn't make a shortcut")
    try:
        _call(link, 20, target, types=(S,))
        _call(link, 9, os.path.dirname(target), types=(S,))
        _call(link, 7, "Macros for games and apps", types=(S,))
        _call(link, 0, _guid("0000010b-0000-0000-C000-000000000046"), ctypes.byref(file), types=(ctypes.c_char_p, P))
        try:
            _call(file, 6, path, True, types=(S, wt.BOOL))
        finally:
            _call(file, 2)
    finally:
        _call(link, 2)


# ---------------------------------------------------------------- doing it
def install(version, desktop=True, startup=False, source=None):
    """Copy the program, then make the shortcuts and the entry in Windows' list of apps."""
    source, dest = source or sys.executable, exe()
    os.makedirs(folder(), exist_ok=True)
    tmp = dest + ".new"
    shutil.copyfile(source, tmp)
    os.replace(tmp, dest)
    start, desk = links()
    make_link(start, dest)
    if desktop:
        make_link(desk, dest)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL) as k:
        for n, v in (("DisplayName", APP), ("DisplayVersion", version), ("Publisher", APP), ("DisplayIcon", dest),
                     ("InstallLocation", folder()), ("UninstallString", f'"{dest}" --uninstall'),
                     ("URLInfoAbout", "https://github.com/ikrowni/overclutch")):
            winreg.SetValueEx(k, n, 0, winreg.REG_SZ, v)
        for n, v in (("NoModify", 1), ("NoRepair", 1), ("EstimatedSize", os.path.getsize(dest) // 1024)):
            winreg.SetValueEx(k, n, 0, winreg.REG_DWORD, v)
    if startup:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, tray.RUN_KEY) as k:
            winreg.SetValueEx(k, tray.RUN_NAME, 0, winreg.REG_SZ, f'"{dest}" --tray')


def note_version(version):
    """Keep Windows' list of apps right after the app updated itself."""
    try:
        if os.path.normcase(os.path.abspath(sys.executable)) == os.path.normcase(exe()):
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, version)
    except OSError:
        pass


def uninstall():
    """Remove everything the installer made. Macros and settings stay. The program file goes once we have closed."""
    for p in links():
        try:
            os.remove(p)
        except OSError:
            pass
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL)
    except OSError:
        pass
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, tray.RUN_KEY, 0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE) as k:
            if exe().lower() in str(winreg.QueryValueEx(k, tray.RUN_NAME)[0]).lower():
                winreg.DeleteValue(k, tray.RUN_NAME)
    except OSError:
        pass


def remove_later():
    """Delete our own files a few seconds after this process ends. Only names we made, never a whole tree."""
    d, files = folder(), [exe(), exe() + ".old", exe() + ".new", exe() + ".download"]
    cmd = "ping -n 4 127.0.0.1 >nul & " + " & ".join(f'del /q "{f}" 2>nul' for f in files) + f' & rmdir "{d}" 2>nul'
    env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI") and k != "_MEIPASS2"}
    subprocess.Popen(f'cmd /d /s /c "{cmd}"', creationflags=0x08000000, cwd=os.environ["LOCALAPPDATA"], env=env,
                     close_fds=True)


# ---------------------------------------------------------------- windows
def _window(title):
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    r = tk.Tk()
    W.S = r.winfo_fpixels("1i") / 96
    W.init_fonts()
    r.title(title)
    r.configure(bg=BG)
    r.resizable(False, False)
    i = tk.Frame(r, bg=BG)
    i.pack(padx=px(32), pady=px(28))
    tk.Frame(i, bg=BG, width=px(400), height=1).pack()
    return r, i


def _center(r):
    r.update_idletasks()
    w, h = r.winfo_reqwidth(), r.winfo_reqheight()
    r.geometry(f"+{(r.winfo_screenwidth() - w) // 2}+{(r.winfo_screenheight() - h) // 2}")
    r.lift()
    r.focus_force()


def run_setup(version, running):
    """The installer window. running() tells whether a copy of the app is open."""
    r, i = _window(f"Install {APP}")
    label(i, f"Install {APP} {version}", F["title"]).pack(anchor="w")
    label(i, "Installs for you only. No administrator rights needed. Macros and settings you already have are kept.",
          F["body"], MUTED, wraplength=px(400), justify="left").pack(anchor="w", pady=(px(8), px(18)))
    st = {"desktop": True, "startup": False}
    for k, t in (("desktop", "Desktop shortcut"), ("startup", "Start with Windows")):
        row = tk.Frame(i, bg=BG)
        row.pack(fill="x", pady=px(6))
        label(row, t, F["body"], TEXT).pack(side="left")
        Toggle(row, st[k], lambda v, k=k: st.update({k: v})).pack(side="right")
    msg = label(i, folder(), F["small"], DIM, wraplength=px(400), justify="left")
    msg.pack(anchor="w", pady=(px(14), px(18)))
    b = tk.Frame(i, bg=BG)
    b.pack(fill="x")

    def go():
        if running():
            return msg.configure(text="Overclutch is open. Right-click its tray icon, choose Quit, then try again.", fg=DANGER)
        try:
            install(version, st["desktop"], st["startup"])
        except OSError as ex:
            return msg.configure(text=f"That didn't work: {ex}", fg=DANGER)
        for w in i.winfo_children()[1:]:
            w.destroy()
        label(i, "Installed", F["title"]).pack(anchor="w")
        label(i, f"{APP} is in your Start menu.", F["body"], MUTED).pack(anchor="w", pady=(px(8), px(18)))

        def start():
            env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI") and k != "_MEIPASS2"}
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
            subprocess.Popen([exe()], env=env, close_fds=True, creationflags=0x208)
            r.destroy()
        Btn(i, f"Open {APP}", None, start, "primary").pack(anchor="e")
    Btn(b, "Install", None, go, "primary", width=px(120)).pack(side="right")
    Btn(b, "Cancel", None, r.destroy, "ghost").pack(side="right", padx=px(8))
    _center(r)
    r.mainloop()


def run_uninstall(running):
    r, i = _window(f"Uninstall {APP}")
    label(i, f"Uninstall {APP}?", F["title"]).pack(anchor="w")
    msg = label(i, "Your macros and settings stay on this PC, in case you come back.", F["body"], MUTED,
                wraplength=px(400), justify="left")
    msg.pack(anchor="w", pady=(px(8), px(18)))
    b = tk.Frame(i, bg=BG)
    b.pack(fill="x")

    def go():
        if running():
            return msg.configure(text="Overclutch is open. Right-click its tray icon, choose Quit, then try again.", fg=DANGER)
        uninstall()
        remove_later()
        r.destroy()
    Btn(b, "Uninstall", None, go, "danger").pack(side="right")
    Btn(b, "Cancel", None, r.destroy, "ghost").pack(side="right", padx=px(8))
    _center(r)
    r.mainloop()
