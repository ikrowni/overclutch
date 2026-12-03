"""Self-updater: checks GitHub Releases, downloads the new .exe, verifies its SHA-256 and swaps it in.

A release must carry two assets: Overclutch.exe and Overclutch.exe.sha256 (the hex digest). Updates without a
matching checksum are refused. Once registry.PUBLIC_KEY is set, Overclutch.exe.minisig is required too. Only the frozen .exe updates itself; running from source just points at the page.
"""
import hashlib, json, os, re, subprocess, sys, urllib.request
import registry

REPO = "ikrowni/overclutch"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
EXE_NAME = "Overclutch.exe"
UA = {"User-Agent": "Overclutch-Updater", "Accept": "application/vnd.github+json"}


PACKS_URL = f"https://raw.githubusercontent.com/{REPO}/main/packs/"


def fetch_pack(name):
    """Bytes of a file from the repo's packs/ folder (index.json or a pack)."""
    if "/" in name or "\\" in name or ".." in name:
        raise ValueError("bad pack name")
    return _get(PACKS_URL + name)


def parse_version(s):
    nums = [int(x) for x in re.findall(r"\d+", str(s))[:3]]
    return tuple(nums + [0] * (3 - len(nums)))


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def _get(url, timeout=8):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def check(current_version):
    """Newest release info if it is newer than current_version, else None. Raises on network errors."""
    rel = json.loads(_get(API_LATEST))
    tag = rel.get("tag_name", "")
    if parse_version(tag) <= parse_version(current_version):
        return None
    assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}
    return {"version": tag.lstrip("vV"), "notes": (rel.get("body") or "").strip(),
            "page": rel.get("html_url", RELEASES_PAGE),
            "exe_url": assets.get(EXE_NAME), "sha_url": assets.get(EXE_NAME + ".sha256"),
            "sig_url": assets.get(EXE_NAME + ".minisig")}


def download(info, progress=None):
    """Download the new exe next to the running one and verify it. Returns the downloaded path."""
    if not (info.get("exe_url") and info.get("sha_url")):
        raise RuntimeError("This release has no downloadable update. Get it from the releases page.")
    want = _get(info["sha_url"]).decode("ascii", "replace").split()[0].strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", want):
        raise RuntimeError("The update's checksum file is invalid.")
    if registry.PUBLIC_KEY and not info.get("sig_url"):
        raise RuntimeError("This update isn't signed, so it was not installed.")
    sig = _get(info["sig_url"]).decode("utf-8", "replace") if registry.PUBLIC_KEY else ""
    folder = os.path.dirname(os.path.abspath(sys.executable))
    part = os.path.join(folder, EXE_NAME + ".download")
    h = hashlib.sha256()
    req = urllib.request.Request(info["exe_url"], headers={"User-Agent": UA["User-Agent"]})
    try:
        with urllib.request.urlopen(req, timeout=30) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if progress and total:
                    progress(done / total)
    except PermissionError:
        raise RuntimeError(f"Can't write to {folder}. Move {EXE_NAME} to a folder you own (like Desktop) "
                           "and try again.")
    if h.hexdigest() != want:
        os.remove(part)
        raise RuntimeError("The download didn't match its checksum, so it was thrown away. Try again later.")
    if registry.PUBLIC_KEY:
        with open(part, "rb") as f:
            ok = registry.verify_file(f.read(), sig)
        if not ok:
            os.remove(part)
            raise RuntimeError("The update's signature is wrong, so it was thrown away.")
    return part


def apply_and_restart(new_path, args=("--updated",)):
    """Swap the running exe for the new one and launch it. The caller must quit right after."""
    cur = os.path.abspath(sys.executable)
    old = cur + ".old"
    if os.path.exists(old):
        os.remove(old)
    os.replace(cur, old)            # Windows allows renaming a running exe, just not deleting it
    try:
        os.replace(new_path, cur)
    except OSError:
        os.replace(old, cur)        # put things back if the swap failed
        raise
    # Start the new version as a fresh program. Without the reset it would inherit this process's PyInstaller
    # environment and run out of *our* temporary unpack folder, which is deleted as we exit.
    env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI") and k != "_MEIPASS2"}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    subprocess.Popen([cur, *args], close_fds=True, env=env,
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0x8) | 0x200)  # new process group


def cleanup_old():
    """Remove the previous version left behind by an update (it was still running during the swap)."""
    if not is_frozen():
        return
    cur = os.path.abspath(sys.executable)
    for p in (cur + ".old", os.path.join(os.path.dirname(cur), EXE_NAME + ".download")):
        try:
            if os.path.exists(p):
                os.remove(p)
        except OSError:
            pass
