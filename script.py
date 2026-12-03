"""Lua scripts in a closed box: no files, no network, no programs, no Python. A script only sees the functions listed in
API below. Memory, text size and work between waits are all limited, and the stop key ends a script at once."""
MAX_SOURCE, MAX_MEMORY, MAX_STEPS = 64 * 1024, 16 << 20, 3_000_000      # MAX_STEPS: Lua steps without a wait
API = ("press", "release", "tap", "wait", "write", "play", "held", "app", "stick", "log")
SENDS = ("press", "release", "tap", "wait", "write", "play")

_BOX = r"""
local source, hooked = ...
local sethook, load, getmeta, type, error, ipairs = debug.sethook, load, getmetatable, type, error, ipairs
local env = {}
for _, n in ipairs({"tonumber", "tostring", "type", "ipairs", "pairs", "next", "select", "error", "assert"}) do env[n] = _G[n] end
env.math = {}
for k, v in pairs(math) do env.math[k] = v end
-- no rep, find, match, gsub or format: one call of those can run for ages or eat memory without ever being interrupted
env.string = {len = string.len, sub = string.sub, upper = string.upper, lower = string.lower, byte = string.byte,
              char = string.char}
env.table = {insert = table.insert, remove = table.remove}
local safe = {}
for k, v in pairs(env.string) do safe[k] = v end
getmeta("").__index = safe
local chunk, err = load(source, "=script", "t", env)
if not chunk then return nil, err end
return function(...)
  local api = {...}
  local names = {"press", "release", "tap", "wait", "write", "play", "held", "app", "stick", "log"}
  for i, n in ipairs(names) do
    local f = api[i]
    env[n] = function(a, b)       -- wrapped, so a script never holds a Python object
      local ta, tb = type(a), type(b)
      if (ta ~= "nil" and ta ~= "string" and ta ~= "number" and ta ~= "boolean") or
         (tb ~= "nil" and tb ~= "string" and tb ~= "number" and tb ~= "boolean") then
        error(n .. " takes text or numbers", 2)
      end
      local r = f(a, b)
      local t = type(r)
      if t == "string" or t == "number" or t == "boolean" then return r end
    end
  end
  for _, n in ipairs({"os", "io", "package", "debug", "require", "load", "loadfile", "dofile", "python", "coroutine",
                      "collectgarbage", "setmetatable", "getmetatable", "rawset", "rawget", "pcall", "xpcall", "print"}) do
    _G[n] = nil
  end
  sethook(function() hooked() end, "", 1000)
  chunk()
  sethook()
end
"""


class Stopped(Exception):
    pass


class ScriptError(Exception):
    pass


def available():
    try:
        import lupa.lua54
        return True
    except ImportError:
        return False


def _no_attributes(obj, name, setting):
    raise AttributeError("not allowed")


def compile_(source, tick=lambda: None):
    """Build a fresh box around a script. Returns start(*functions); raises ScriptError for a typing mistake."""
    import lupa.lua54 as lua
    if len(source.encode("utf-8", "replace")) > MAX_SOURCE:
        raise ScriptError("the script is too long")
    rt = lua.LuaRuntime(register_eval=False, register_builtins=False, max_memory=MAX_MEMORY,
                        attribute_filter=_no_attributes, unpack_returned_tuples=True)
    try:
        out = rt.execute(_BOX, source, tick)
    except lua.LuaError as ex:
        raise ScriptError(clean(ex))
    if isinstance(out, tuple):
        raise ScriptError(clean(out[1]))
    return out


def clean(ex):
    return str(ex).split("\nstack traceback")[0].strip()[:200]


def check(source):
    """None when the script can be read, else what is wrong."""
    try:
        compile_(source)
    except ScriptError as ex:
        return str(ex)
    return None


def run(source, funcs, stopped):
    """Run a script. funcs: name -> function for every name in API. True when it reached its end, False when stopped."""
    import lupa.lua54 as lua
    work = [0]

    def tick():
        work[0] += 1000
        if stopped():
            raise Stopped
        if work[0] > MAX_STEPS:
            raise ScriptError("too much work without a wait()")

    def guard(name):
        fn = funcs[name]

        def call(a=None, b=None):
            if stopped():
                raise Stopped
            r = fn(*[x for x in (a, b) if x is not None])
            if name in SENDS:
                work[0] = 0
                if r is False:
                    raise Stopped
            return r
        return call
    try:
        compile_(source, tick)(*[guard(n) for n in API])
    except Stopped:
        return False
    except (lua.LuaError, MemoryError, TypeError, ValueError, KeyError, AttributeError, OverflowError) as ex:
        raise ScriptError(clean(ex) or "something went wrong")
    return not stopped()
