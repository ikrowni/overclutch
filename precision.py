"""High-precision scheduling: absolute deadlines on the performance counter, high-resolution waitable timers with a
short final spin, MMCSS on playback threads, waits that can be interrupted at once, and a log of how far each input
landed from its deadline."""
import collections, csv, ctypes, ctypes.wintypes as wt, sys, threading, time

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
now_ns = time.perf_counter_ns

kernel32.CreateWaitableTimerExW.restype = wt.HANDLE
kernel32.CreateWaitableTimerExW.argtypes = (wt.LPVOID, wt.LPCWSTR, wt.DWORD, wt.DWORD)
kernel32.SetWaitableTimer.argtypes = (wt.HANDLE, ctypes.POINTER(wt.LARGE_INTEGER), wt.LONG, wt.LPVOID, wt.LPVOID,
                                      wt.BOOL)
kernel32.CreateEventW.restype = wt.HANDLE
kernel32.CreateEventW.argtypes = (wt.LPVOID, wt.BOOL, wt.BOOL, wt.LPCWSTR)
kernel32.SetEvent.argtypes = (wt.HANDLE,)
kernel32.CloseHandle.argtypes = (wt.HANDLE,)
kernel32.WaitForSingleObject.argtypes = (wt.HANDLE, wt.DWORD)
kernel32.WaitForMultipleObjects.argtypes = (wt.DWORD, ctypes.POINTER(wt.HANDLE), wt.BOOL, wt.DWORD)
kernel32.GetCurrentThread.restype = wt.HANDLE
kernel32.SetThreadPriority.argtypes = (wt.HANDLE, ctypes.c_int)
kernel32.GetCurrentProcess.restype = wt.HANDLE
kernel32.SetProcessInformation.argtypes = (wt.HANDLE, ctypes.c_int, wt.LPVOID, wt.DWORD)
try:
    _avrt = ctypes.WinDLL("avrt", use_last_error=True)
    _avrt.AvSetMmThreadCharacteristicsW.restype = wt.HANDLE
    _avrt.AvSetMmThreadCharacteristicsW.argtypes = (wt.LPCWSTR, ctypes.POINTER(wt.DWORD))
    _avrt.AvRevertMmThreadCharacteristics.argtypes = (wt.HANDLE,)
except (OSError, AttributeError):
    _avrt = None

HIGH_RES, TIMER_ALL_ACCESS = 0x2, 0x1F0003
SPIN_NS = 1_500_000      # wake this long before a deadline and spin the rest
SLIP_NS = 2_000_000      # later than this: push the rest of the macro back instead of squeezing its holds


class POWER_THROTTLING(ctypes.Structure):
    _fields_ = [("Version", wt.ULONG), ("ControlMask", wt.ULONG), ("StateMask", wt.ULONG)]


def prepare_process():
    """Ask Windows not to slow this process down while it's hidden in the tray, and let a playback thread get the
    interpreter back quickly when the UI is busy."""
    sys.setswitchinterval(0.0005)
    try:   # ProcessPowerThrottling = 4; take control of EXECUTION_SPEED | IGNORE_TIMER_RESOLUTION, both off
        st = POWER_THROTTLING(1, 0x1 | 0x4, 0)
        if not kernel32.SetProcessInformation(kernel32.GetCurrentProcess(), 4, ctypes.byref(st), ctypes.sizeof(st)):
            st.ControlMask = 0x1            # Windows 10 doesn't know the timer flag
            kernel32.SetProcessInformation(kernel32.GetCurrentProcess(), 4, ctypes.byref(st), ctypes.sizeof(st))
    except Exception:
        pass


class StopToken:
    """A stop flag that also wakes a thread in the middle of a wait."""

    def __init__(self):
        self._flag = False
        self._h = kernel32.CreateEventW(None, True, False, None)

    def is_set(self):
        return self._flag

    def wait(self, ms=None):
        """Sleep until stopped (or `ms` passes) without spinning. True if stopped."""
        if ms is not None:
            return not wait_until(now_ns() + int(ms * 1e6), self, spin=0)
        while not self._flag:
            if self._h:
                kernel32.WaitForSingleObject(self._h, 1000)
            else:
                time.sleep(0.01)
        return True

    def set(self):
        self._flag = True
        if self._h:
            kernel32.SetEvent(self._h)

    def __del__(self):
        h, self._h = getattr(self, "_h", None), None
        if h:
            kernel32.CloseHandle(h)


class _Timer:
    """One waitable timer per thread, closed with the thread."""

    def __init__(self):
        self.h = kernel32.CreateWaitableTimerExW(None, None, HIGH_RES, TIMER_ALL_ACCESS)
        self.high_res = bool(self.h)
        if not self.h:      # before Windows 10 1803
            self.h = kernel32.CreateWaitableTimerExW(None, None, 0, TIMER_ALL_ACCESS)
        self.due = wt.LARGE_INTEGER()

    def __del__(self):
        h, self.h = getattr(self, "h", None), None
        if h:
            kernel32.CloseHandle(h)


_local = threading.local()


def _timer():
    t = getattr(_local, "timer", None)
    if t is None:
        t = _local.timer = _Timer()
    return t


def wait_until(deadline, stop=None, spin=None):
    """Block until perf_counter_ns() reaches `deadline`. False if `stop` was set (returns at once, mid-wait)."""
    t = None
    spin = SPIN_NS if spin is None else spin
    while True:
        if stop is not None and stop.is_set():
            return False
        rem = deadline - now_ns()
        if rem <= spin:
            break
        t = t or _timer()
        t.due.value = -max(1, (rem - spin) // 100)
        if not t.h or not kernel32.SetWaitableTimer(t.h, ctypes.byref(t.due), 0, None, None, False):
            time.sleep(min(rem - spin, 5_000_000) / 1e9)
        elif stop is not None and stop._h:
            kernel32.WaitForMultipleObjects(2, (wt.HANDLE * 2)(stop._h, t.h), False, 0xFFFFFFFF)
        else:
            kernel32.WaitForSingleObject(t.h, 0xFFFFFFFF)
    while now_ns() < deadline:
        if stop is not None and stop._flag:
            return False
    return not (stop is not None and stop._flag)


class realtime_thread:
    """`with realtime_thread():` registers the calling thread with MMCSS as "Games" (falls back to a high thread
    priority when the service isn't available)."""

    def __enter__(self):
        self.h = None
        if _avrt:
            idx = wt.DWORD(0)
            try:
                self.h = _avrt.AvSetMmThreadCharacteristicsW("Games", ctypes.byref(idx))
            except OSError:
                pass
        if not self.h:
            kernel32.SetThreadPriority(kernel32.GetCurrentThread(), 2)
        _timer()
        return self

    def __exit__(self, *_):
        if self.h:
            _avrt.AvRevertMmThreadCharacteristics(self.h)
        else:
            kernel32.SetThreadPriority(kernel32.GetCurrentThread(), 0)


class Clock:
    """A macro's timeline. Waits add to one absolute deadline, so small errors never pile up. After a big stall
    (over SLIP_NS) the rest of the timeline moves back, so key holds keep their length."""

    def __init__(self, stop=None):
        self.stop = stop
        self.due = now_ns()
        self.slips = 0

    def wait(self, ms):
        self.due += int(ms * 1e6)
        return wait_until(self.due, self.stop)

    def settle(self, at):
        """Call with the time an input was really sent."""
        if at - self.due > SLIP_NS:
            self.due = at
            self.slips += 1

    def restart(self):
        self.due = now_ns()


# ---------------------------------------------------------------- measurements
Event = collections.namedtuple("Event", "macro what due sent done")   # ns on the performance counter


class TimingLog:
    """The most recent inputs with when each was due and when it was really sent. Typed text is logged as "text",
    never as characters."""

    def __init__(self, size=5000):
        self.events = collections.deque(maxlen=size)
        self.total = 0

    def add(self, macro, what, due, sent, done):
        self.events.append(Event(macro, what, due, sent, done))
        self.total += 1

    def clear(self):
        self.events.clear()
        self.total = 0

    def snapshot(self):
        return list(self.events)


def percentile(sorted_vals, q):
    """Nearest-rank percentile of an already sorted list."""
    n = len(sorted_vals)
    return sorted_vals[min(n - 1, max(0, -(-n * q // 100) - 1))]


def summarize(errors_ms):
    if not errors_ms:
        return None
    e = sorted(abs(x) for x in errors_ms)
    n = len(e)
    return {"count": n, "avg": sum(e) / n, "p50": percentile(e, 50), "p95": percentile(e, 95),
            "p99": percentile(e, 99), "worst": e[-1], "within_1ms": sum(x <= 1.0 for x in e) / n}


def errors_ms(events):
    return [(e.sent - e.due) / 1e6 for e in events]


def write_csv(path, events):
    t0 = events[0].due if events else 0
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(("macro", "input", "scheduled_ms", "actual_ms", "error_ms", "send_call_ms"))
        for e in events:
            name = e.macro if e.macro[:1] not in "=+-@" else "'" + e.macro    # never a spreadsheet formula
            w.writerow((name, e.what, f"{(e.due - t0) / 1e6:.4f}", f"{(e.sent - t0) / 1e6:.4f}",
                        f"{(e.sent - e.due) / 1e6:.4f}", f"{(e.done - e.sent) / 1e6:.4f}"))


def benchmark(count=300, progress=None, stop=None, seed=7):
    """Time `count` waits of 2-30 ms on a playback thread without sending anything."""
    import random
    rnd, out = random.Random(seed), []
    with realtime_thread():
        clock = Clock(stop)
        for i in range(count):
            if not clock.wait(rnd.uniform(2, 30)):
                break
            t = now_ns()
            out.append(Event("Benchmark", "wait", clock.due, t, t))
            clock.settle(t)
            if progress and i % 20 == 19:
                progress((i + 1) / count)
    return out
