"""Maintainer tool for packs/. `check` is what GitHub runs on every change.
  python tools/packs.py check            validate every pack and the index
  python tools/packs.py index            refresh checksums and macro counts in index.json
  python tools/packs.py keygen KEYFILE   make a signing key (keep the file out of the repo)
  python tools/packs.py sign KEYFILE     write packs/index.json.minisig"""
import base64, json, os, re, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import registry

PACKS = os.path.join(ROOT, "packs")
INDEX = os.path.join(PACKS, "index.json")


def read(name):
    with open(os.path.join(PACKS, name), "rb") as f:
        return f.read()


def app_version():
    with open(os.path.join(ROOT, "app.py"), encoding="utf-8") as f:
        return re.search(r'^APP_VERSION = "(.+)"', f.read(), re.M)[1]


def check():
    errors, policy = [], registry.load_policy(ROOT)
    if not policy["games"]:
        errors.append("policy.json is missing or broken")
    index = json.loads(read("index.json"))
    ids = set()
    for pk in index["packs"]:
        n = pk.get("id", "?")
        for k in ("id", "name", "description", "file", "version", "risk", "sha256"):
            if not isinstance(pk.get(k), str):
                errors.append(f"{n}: {k} is missing")
        if n in ids:
            errors.append(f"{n}: listed twice")
        ids.add(n)
        if not re.fullmatch(r"[a-z0-9-]+\.ocmacro", str(pk.get("file"))):
            errors.append(f"{n}: bad file name")
            continue
        err = registry.check_pack(pk, read(pk["file"]), app_version(), policy)
        if err:
            errors.append(f"{n}: {err}")
    listed = {pk.get("file") for pk in index["packs"]}
    errors += [f"{f}: not in the index" for f in os.listdir(PACKS) if f.endswith(".ocmacro") and f not in listed]
    if registry.PUBLIC_KEY:
        try:
            registry.load_index(read("index.json"), read("index.json.minisig").decode())
        except (OSError, ValueError) as ex:
            errors.append(f"index.json: {ex}")
    print("\n".join(errors) or f"{len(ids)} packs OK")
    return 1 if errors else 0


def main(a):
    cmd = a[0] if a else ""
    if cmd == "check":
        return check()
    if cmd == "index":
        index = json.loads(read("index.json"))
        for pk in index["packs"]:
            raw = read(pk["file"])
            pk["sha256"], pk["macros"] = registry.sha256(raw), len(json.loads(raw)["macros"])
        with open(INDEX, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(index, indent=2) + "\n")
        return check()
    if cmd == "keygen" and len(a) == 2:
        if os.path.exists(a[1]):
            return print("that file already exists") or 1
        seed, kid = os.urandom(32), os.urandom(8)
        with open(a[1], "w", encoding="ascii") as f:
            json.dump({"seed": base64.b64encode(seed).decode(), "id": base64.b64encode(kid).decode()}, f)
        print("PUBLIC_KEY =", base64.b64encode(b"Ed" + kid + registry.ed25519_public(seed)[0]).decode())
        return 0
    if cmd == "sign" and len(a) == 2:
        with open(a[1], encoding="ascii") as f:
            k = json.load(f)
        sig = registry.minisign_sign(base64.b64decode(k["seed"]), base64.b64decode(k["id"]),
                                     registry.canon(read("index.json")), f"timestamp:{int(time.time())}")
        with open(INDEX + ".minisig", "w", encoding="ascii", newline="\n") as f:
            f.write(sig)
        return check()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
