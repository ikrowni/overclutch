"""Describe a macro in words and get a draft from a model on this PC (Ollama). Nothing leaves the computer, only the typed
sentence is sent, and the result is a preview that never runs by itself."""
import json, urllib.request

URL = "http://127.0.0.1:11434"
KINDS = {"press": ("key",), "release": ("key",), "tap": ("key", "hold_ms"), "delay": ("ms",), "text": ("text",)}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_open = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect).open      # never through a proxy


def _call(path, body=None, timeout=3):
    req = urllib.request.Request(URL + path, headers={"Content-Type": "application/json"},
                                 data=json.dumps(body).encode() if body is not None else None)
    with _open(req, timeout=timeout) as r:
        return json.loads(r.read(1 << 20))


def models():
    """Names of the models installed here (empty when Ollama isn't running)."""
    try:
        return [str(m["name"]) for m in _call("/api/tags")["models"]]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def schema(keys):
    ms = {"type": "number", "minimum": 0, "maximum": 60000}
    field = {"key": {"type": "string", "enum": sorted(keys)}, "hold_ms": ms, "ms": ms, "text": {"type": "string"}}
    steps = [{"type": "object", "properties": {"type": {"const": k}, **{f: field[f] for f in fs}},
              "required": ["type", *fs]} for k, fs in KINDS.items()]
    return {"type": "object", "required": ["name", "steps"], "properties": {
        "name": {"type": "string"}, "steps": {"type": "array", "maxItems": 100, "items": {"anyOf": steps}}}}


def clean(doc, keys):
    """(name, steps) from a model's answer. Raises ValueError when it isn't a usable macro."""
    import registry
    if not isinstance(doc, dict) or not isinstance(doc.get("steps"), list) or not doc["steps"]:
        raise ValueError("the model didn't give any steps")
    steps = []
    for s in doc["steps"][:100]:
        if not isinstance(s, dict) or not isinstance(s.get("type"), str) or s["type"] not in KINDS:
            raise ValueError("the model used a step Overclutch doesn't have")
        need = KINDS[s["type"]]
        keep = {k: s[k] for k in ("type", *need) if k in s}
        if need[0] not in keep:
            raise ValueError("a step is incomplete")
        if need[0] == "key" and (not isinstance(keep["key"], str) or keep["key"] not in keys):
            raise ValueError(f"there is no key called {str(keep['key'])[:30]}")
        if s["type"] == "tap":
            keep.setdefault("hold_ms", 10)
        steps.append(keep)
    err = registry.check_steps(steps, "draft")
    if err:
        raise ValueError(err)
    down = []
    for s in steps:
        if s["type"] == "press" and s["key"] not in down:
            down.append(s["key"])
        elif s["type"] == "release" and s["key"] in down:
            down.remove(s["key"])
    steps += [{"type": "release", "key": k} for k in down]
    return str(doc.get("name") or "Draft")[:60], steps


def draft(model, words, keys):
    sys = ("You write keyboard and mouse macros as JSON. Use only the allowed step types and key names. Times are in "
           "milliseconds. Put a short delay between separate actions. Release every key you press.")
    r = _call("/api/chat", {"model": model, "stream": False, "format": schema(keys), "options": {"temperature": 0},
                            "messages": [{"role": "system", "content": sys},
                                         {"role": "user", "content": words[:2000]}]}, 120)
    try:
        doc = json.loads(r["message"]["content"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("the model's answer couldn't be read")
    return clean(doc, keys)
