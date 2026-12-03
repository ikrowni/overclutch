"""Local control: a small WebSocket server on 127.0.0.1 so a Stream Deck, Touch Portal, AutoHotkey or a script can run
macros. Off unless switched on, every client must send the token first, and web pages are refused."""
import base64, hashlib, hmac, json, socket, struct, threading

MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_FRAME, MAX_CLIENTS, PORT = 64 * 1024, 8, 17817


class Closed(Exception):
    pass


def read_exact(sock, n):
    out = b""
    while len(out) < n:
        part = sock.recv(n - len(out))
        if not part:
            raise Closed
        out += part
    return out


def read_frame(sock):
    """(opcode, payload) of one client frame."""
    a, b = read_exact(sock, 2)
    if a & 0x70 or not b & 0x80:          # extensions are never agreed on; clients must mask
        raise Closed
    n = b & 0x7F
    if n == 126:
        n = struct.unpack(">H", read_exact(sock, 2))[0]
    elif n == 127:
        n = struct.unpack(">Q", read_exact(sock, 8))[0]
    if n > MAX_FRAME or not a & 0x80:     # no fragments: every command fits in one frame
        raise Closed
    mask = read_exact(sock, 4)
    data = read_exact(sock, n)
    return a & 0x0F, bytes(c ^ mask[i & 3] for i, c in enumerate(data))


def send_frame(sock, payload, op=1):
    n = len(payload)
    head = bytes([0x80 | op]) + (bytes([n]) if n < 126 else b"\x7e" + struct.pack(">H", n) if n < 65536 else
                                 b"\x7f" + struct.pack(">Q", n))
    sock.sendall(head + payload)


def handshake(sock):
    raw = b""
    while b"\r\n\r\n" not in raw:
        part = sock.recv(2048)
        if not part or len(raw) > 8192:
            raise Closed
        raw += part
    head, _, rest = raw.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    h = {k.strip().lower(): v.strip() for k, _, v in (ln.partition(":") for ln in lines[1:])}
    host = h.get("host", "").rsplit(":", 1)[0]
    origin = h.get("origin", "")
    # a web page the user visits could try to connect here: browsers always send their Origin, and a hostile domain
    # can point at 127.0.0.1, so both are checked
    ok = lines[0].startswith("GET ") and h.get("upgrade", "").lower() == "websocket" and \
        h.get("sec-websocket-key") and host in ("127.0.0.1", "localhost") and \
        not origin.startswith(("http:", "https:", "null")) and not rest
    if not ok:
        sock.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        raise Closed
    key = base64.b64encode(hashlib.sha1((h["sec-websocket-key"] + MAGIC).encode()).digest()).decode()
    sock.sendall(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                 f"Sec-WebSocket-Accept: {key}\r\n\r\n".encode())


class Server:
    """handle(command dict) -> reply dict, called on a client's own thread."""

    def __init__(self, token, handle, port=PORT):
        self.token, self.handle, self.port = token, handle, port
        self.clients, self.lock, self.sock = set(), threading.Lock(), None

    def start(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):      # nobody else may share our port
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind(("127.0.0.1", self.port))
            s.listen(4)
        except OSError:
            s.close()
            raise
        self.sock, self.port = s, s.getsockname()[1]
        threading.Thread(target=self._accept, args=(s,), daemon=True).start()

    def stop(self):
        s, self.sock = self.sock, None
        with self.lock:
            socks = list(self.clients) + ([s] if s else [])
        for c in socks:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            c.close()

    def _accept(self, s):
        while self.sock is s:
            try:
                c, _ = s.accept()
            except OSError:
                return
            with self.lock:
                if self.sock is not s or len(self.clients) >= MAX_CLIENTS:
                    c.close()
                    continue
                self.clients.add(c)
            threading.Thread(target=self._client, args=(c,), daemon=True).start()

    def _client(self, c):
        def too_slow():
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        limit = threading.Timer(5, too_slow)      # the whole login has to fit in this, however it is sliced up
        limit.daemon = True
        try:
            limit.start()
            handshake(c)
            authed = False
            while True:
                op, data = read_frame(c)
                if not authed and op != 1:
                    return               # the token comes first
                if op == 8:
                    send_frame(c, data[:2], 8)
                    return
                if op == 9:
                    send_frame(c, data, 10)
                    continue
                if op != 1:
                    continue
                try:
                    msg = json.loads(data)
                    if not isinstance(msg, dict):
                        raise ValueError
                except ValueError:
                    msg = {}
                if not authed:
                    if not hmac.compare_digest(str(msg.get("token", "")).encode(), self.token.encode()):
                        send_frame(c, b'{"ok": false, "error": "wrong token"}')
                        return
                    authed = True
                    limit.cancel()
                    reply = {"ok": True}
                else:
                    try:
                        reply = self.handle(msg)
                    except Exception as ex:
                        reply = {"ok": False, "error": str(ex)[:200]}
                if "id" in msg:
                    reply["id"] = msg["id"]
                send_frame(c, json.dumps(reply).encode())
        except (Closed, OSError, RecursionError):
            pass
        finally:
            limit.cancel()
            with self.lock:
                self.clients.discard(c)
            c.close()


def make_handler(store, executor, inputs):
    import engine, logic

    def find(msg):
        want = str(msg.get("macro", ""))
        ms = store.data["macros"]
        return next((m for m in ms if m["id"] == want), None) or \
            next((m for m in ms if m["name"].lower() == want.lower()), None)

    def handle(msg):
        cmd = msg.get("cmd")
        if cmd == "state":
            return {"ok": True, "enabled": executor.enabled, "running": sorted(executor.active),
                    "layers": [l["id"] for l in executor.active_layers()],
                    "contexts": sorted(engine.active_now(store.data, inputs)), "app": inputs.fg_exe}
        if cmd == "list":
            return {"ok": True, "macros": [{"id": m["id"], "name": m["name"], "enabled": bool(m.get("enabled"))}
                                           for m in store.data["macros"]],
                    "layers": [{"id": l["id"], "name": l["name"]} for l in logic.layers_of(store.data["settings"])]}
        if cmd == "stop_all":
            executor.panic()
            return {"ok": True}
        if cmd in ("run", "stop"):
            m = find(msg)
            if not m:
                return {"ok": False, "error": "no such macro"}
            if cmd == "stop":
                executor.stop_macro(m["id"])
                return {"ok": True}
            if not executor.enabled or executor.suspended or executor.capturing:
                return {"ok": False, "error": "macros are paused"}
            if not m.get("enabled"):
                return {"ok": False, "error": "that macro is switched off"}
            if m.get("profile", "global") not in engine.active_now(store.data, inputs):
                return {"ok": False, "error": "its game or app is not in front"}
            executor.trigger(m)
            return {"ok": True}
        if cmd == "layer":
            l = logic.layer_by_id(store.data["settings"], msg.get("layer"))
            if not l or l.get("mode", "hold") == "hold":
                return {"ok": False, "error": "no such on/off layer"}
            executor.set_layer(l["id"], bool(msg.get("on", True)))
            return {"ok": True}
        if cmd == "pause":
            executor.set_enabled(not msg.get("on", True))
            return {"ok": True}
        return {"ok": False, "error": "unknown command"}
    return handle
