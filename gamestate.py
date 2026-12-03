"""Match events from official game feeds. Read only: nothing is ever sent to a game, and an event can never run a macro.
It can only play a sound or work the music keys."""
import hmac, http.server, json, socket, threading, time

EVENTS = (("A match starts", "match_start"), ("A round starts", "round_start"), ("A goal is scored", "goal"),
          ("A goal replay starts", "replay"), ("A match ends", "match_end"), ("You leave the match", "left"))
ACTIONS = (("Play or pause music", "media"), ("Mute or unmute sound", "mute"), ("Play a short sound", "beep"))
RL_PORT, CS_PORT = 49123, 17818
RL_EVENTS = {"MatchInitialized": "match_start", "RoundStarted": "round_start", "GoalScored": "goal",
             "GoalReplayStart": "replay", "MatchEnded": "match_end", "MatchDestroyed": "left"}


class JsonStream:
    """Splits a stream of JSON objects that follow each other with nothing in between."""

    def __init__(self, limit=1 << 20):
        self.buf, self.limit, self.dec, self.raw = "", limit, json.JSONDecoder(), b""

    def feed(self, data):
        self.raw += data
        good = len(self.raw)
        for cut in range(4):       # a character may be cut in half at the end
            try:
                text = self.raw[:good - cut].decode("utf-8")
                good -= cut
                break
            except UnicodeDecodeError:
                continue
        else:
            text = self.raw.decode("utf-8", "replace")
        self.buf, self.raw = self.buf + text, self.raw[good:]
        out = []
        while True:
            s = self.buf.lstrip(" \r\n\t\0")
            if s and s[0] != "{":                       # lost our place: go to the next object
                i = s.find("{")
                s = s[i:] if i >= 0 else ""
            try:
                obj, end = self.dec.raw_decode(s)
            except (ValueError, RecursionError):
                self.buf = s if len(s) < self.limit else ""
                return out
            self.buf = s[end:]
            out.append(obj)


def rl_event(msg):
    return RL_EVENTS.get(msg.get("Event")) if isinstance(msg, dict) and isinstance(msg.get("Event"), str) else None


class CsState:
    """Turns Counter-Strike state reports into events."""

    def __init__(self):
        self.map = self.round = None

    @staticmethod
    def _phase(d, k):
        v = d.get(k)
        v = v.get("phase") if isinstance(v, dict) else None
        return v if isinstance(v, str) else None

    def feed(self, d):
        m, r = self._phase(d, "map"), self._phase(d, "round")
        out = []
        if m != self.map:
            if m == "live" and self.map != "intermission":
                out.append("match_start")
            elif m == "gameover":
                out.append("match_end")
            elif m is None and self.map:
                out.append("left")
        if r == "live" and self.round != "live":
            out.append("round_start")
        self.map, self.round = m, r
        return out


class RocketLeague:
    """Listens to the game's own Stats API on this PC, when the player has switched it on."""

    def __init__(self, on_event, port=RL_PORT):
        self.on_event, self.port, self.on, self.connected = on_event, port, False, False
        self._sock, self._gen = None, 0

    def start(self):
        if not self.on:
            self.on = True
            self._gen += 1
            threading.Thread(target=self._run, args=(self._gen,), daemon=True).start()

    def stop(self):
        self.on = False
        self._gen += 1
        s = self._sock
        if s:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _run(self, gen):
        while gen == self._gen:
            try:
                with socket.create_connection(("127.0.0.1", self.port), 2) as s:
                    self._sock, self.connected = s, True
                    s.settimeout(None)
                    js = JsonStream()
                    while gen == self._gen:
                        data = s.recv(65536)
                        if not data:
                            break
                        for msg in js.feed(data):
                            ev = rl_event(msg)
                            if ev and gen == self._gen:
                                self.on_event(ev)
            except OSError:
                pass
            if gen == self._gen:
                self._sock, self.connected = None, False
            for _ in range(50):
                if gen != self._gen:
                    return
                time.sleep(0.1)


class CounterStrike:
    """Receives Counter-Strike's Game State Integration posts on 127.0.0.1. Each post must carry our token."""

    def __init__(self, token, on_event, port=CS_PORT):
        self.token, self.on_event, self.port, self.state, self.srv = token, on_event, port, CsState(), None

    def start(self):
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            timeout = 5

            def do_POST(self):
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    d = json.loads(self.rfile.read(n)) if 0 < n < 1 << 20 else {}
                    tok = str(d["auth"]["token"])
                except (ValueError, AttributeError, KeyError, TypeError, RecursionError, OSError):
                    d, tok = {}, ""
                ok = hmac.compare_digest(tok.encode("utf-8", "replace"), outer.token.encode())
                if ok:
                    for ev in outer.state.feed(d):
                        outer.on_event(ev)
                self.send_response(200 if ok else 403)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        class S(http.server.ThreadingHTTPServer):
            allow_reuse_address = False
            daemon_threads = True

            def handle_error(self, request, client_address):
                pass
        self.srv = S(("127.0.0.1", self.port), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self):
        if self.srv:
            self.srv.shutdown()
            self.srv.server_close()
            self.srv = None


def cs_config(token, port=CS_PORT):
    return ('"Overclutch"\n{\n  "uri" "http://127.0.0.1:%d"\n  "timeout" "5.0"\n  "buffer" "0.1"\n  "throttle" "0.5"\n'
            '  "heartbeat" "30.0"\n  "auth" { "token" "%s" }\n  "data" { "map" "1" "round" "1" }\n}\n' % (port, token))
