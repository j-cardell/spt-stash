#!/usr/bin/env python3
"""SPT Stash — shared HTTPS helper so AppImage/PyInstaller bundles trust public roots."""

import contextlib
import fcntl
import json
import math
import ssl
import threading
import time
import urllib.error
import urllib.request

import certifi

from .. import paths
from ..version import __version__


def https_context():
    """Return an SSL context backed by certifi so bundled binaries trust the same roots."""
    return ssl.create_default_context(cafile=certifi.where())


LONGEST_WAIT = 60  # seconds a request waits out a "slow down"; when the Forge wants longer, nothing is sent until then
# The Forge blocks an address for an hour over 50 API requests in a minute, and bans it for a day or more over 1,500 in
# 24 hours (announced January 1, 2027; https://sp-mod.com/docs/#rate-limits still says 100 a minute). Its X-RateLimit
# headers describe another, looser limit.
PER_MINUTE = 40
PER_DAY = 1200
BLOCKED_FOR = 3600  # how long a block lasts; a ban is looked at again this often

this_thread = threading.local()  # .stop: a callable that is true once this thread should finish, for waits deep inside a request
_memory = {}  # the same as the file below, for when it can't be written
_waits = {}  # {thread: (when it goes on, whether the Forge asked for it)}, the short waits going on right now


class ForgeBusy(urllib.error.HTTPError):
    """Nothing is sent to the Forge for a while: it asked for a long pause, banned this address, or the day's share is used."""

    def __init__(self, url, seconds, why="pause"):
        super().__init__(url, 429, "Too Many Requests", {"Retry-After": str(seconds)}, None)
        self.minutes = math.ceil(seconds / 60)
        self.why = why

    def __str__(self):
        wait = f"about {self.minutes} minute{'s' if self.minutes != 1 else ''}"
        if self.why == "ban":
            return f"The Forge banned your network for now, because it got too many requests from it in a day. SPT Stash tries again in {wait}."
        if self.why == "day":
            return f"SPT Stash stopped asking the Forge, so your network doesn't get banned for too many requests in a day. It can go on in {wait}."
        return f"The Forge asked us to wait {wait}."


@contextlib.contextmanager
def _request_log():
    """What was sent to the Forge's API in the last 24 hours and any pause it asked for, shared by every running copy of the app."""
    global _memory
    try:
        f = open(paths.CACHE_DIR / "forge_requests.json", "a+", encoding="utf-8")
    except OSError:
        f = None
    with f or contextlib.nullcontext():
        log = _memory
        if f:
            fcntl.flock(f, fcntl.LOCK_EX)  # until it is closed
            f.seek(0)
            try:
                saved = json.load(f)
                log = {"times": [float(t) for t in saved["times"]], "quiet_until": float(saved["quiet_until"]), "why": str(saved["why"])}
            except (ValueError, KeyError, TypeError):
                pass  # new or damaged: go on with what this copy knows
        log = {"times": [], "quiet_until": 0.0, "why": "pause", **log}
        yield log
        _memory = log
        if f:
            try:
                f.seek(0)
                f.truncate()
                json.dump(log, f)
                f.flush()
            except OSError:
                pass


def _span(seconds):
    minutes = math.ceil(seconds / 60)
    if minutes > 90:
        return f"about {round(minutes / 60)} hours"
    return f"about {minutes} minute{'s' if minutes != 1 else ''}"


def pause_note():
    """One line on why nothing is being asked of the Forge right now, or "" when nothing holds it up."""
    now, log = time.time(), _memory
    left = log.get("quiet_until", 0) - now
    if 0 < left <= 86400:
        if log.get("why") == "ban":
            return f"The Forge banned your network for now. Trying again in {_span(left)}"
        return f"The Forge asked us to pause. Back in {_span(left)}"
    times = [t for t in log.get("times", ()) if now - 86400 < t <= now]
    if len(times) >= PER_DAY:
        return f"Paused to stay under the Forge's daily limit. Back in {_span(times[-PER_DAY] + 86400 - now)}"
    until, asked = max(list(_waits.values()), default=(0, False))
    if until <= now:
        return ""
    return f"The Forge asked us to wait {math.ceil(until - now)}s" if asked else f"Waiting {math.ceil(until - now)}s to stay under the Forge's limit"


@contextlib.contextmanager
def _waiting(until, asked):
    _waits[threading.get_ident()] = (until, asked)
    try:
        yield
    finally:
        _waits.pop(threading.get_ident(), None)


def _check_pause(url, log, now):
    left = log["quiet_until"] - now
    if 0 < left <= 86400:  # more than a day is a clock that was wrong
        raise ForgeBusy(url, math.ceil(left), log["why"])


def _take_turn(url, stop):
    """Wait until an API request fits the Forge's limits, and count it. Raises ForgeBusy when that is not soon."""
    while True:
        with _request_log() as log:
            now = time.time()
            _check_pause(url, log, now)
            times = log["times"] = sorted(t for t in log["times"] if now - 86400 < t <= now)
            if len(times) >= PER_DAY:
                raise ForgeBusy(url, math.ceil(times[-PER_DAY] + 86400 - now), "day")
            if len(times) < PER_MINUTE or times[-PER_MINUTE] <= now - 60:
                times.append(now)
                return
            ready = times[-PER_MINUTE] + 60
        with _waiting(ready, False):
            while time.time() < ready:
                if stop and stop():
                    raise InterruptedError("stopped while waiting for a turn")
                time.sleep(0.25)


def _pause(url, seconds, why="pause"):
    with _request_log() as log:
        log.update(quiet_until=time.time() + seconds, why=why)
    return ForgeBusy(url, seconds, why)


def urlopen_with_certs(url, timeout=8, stop=None):
    """Open a URL using the certifi CA bundle; falls back to system defaults on SSL errors.

    Requests to the Forge's API are kept under its limits. Asking again during a long pause could make it longer, so until
    it is over ForgeBusy is raised without asking."""
    forge, api = url.startswith("https://sp-mod.com/"), url.startswith("https://sp-mod.com/api/")
    if api:
        _take_turn(url, stop or getattr(this_thread, "stop", None))
    elif forge:
        with _request_log() as log:
            _check_pause(url, log, time.time())
    try:
        return _urlopen(url, timeout)
    except urllib.error.HTTPError as e:
        pause = str(e.headers.get("Retry-After", ""))
        seconds = int(pause) if pause.isdigit() else BLOCKED_FOR if api else 0
        if forge and e.code == 429 and seconds > LONGEST_WAIT:
            raise _pause(url, seconds) from e
        if api and e.code == 403 and b"API_BANNED" in e.read():
            raise _pause(url, BLOCKED_FOR, "ban") from e
        raise


def _urlopen(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": f"SPT-Stash/{__version__}"})  # the Forge asks apps to say who they are
    try:
        return urllib.request.urlopen(req, context=https_context(), timeout=timeout)
    except ssl.SSLError:
        return urllib.request.urlopen(req, timeout=timeout)


def urlopen_retry(url, timeout=8, tries=4, on_wait=None, stop=None):
    """urlopen_with_certs that backs off on HTTP 429/503, honoring Retry-After (a pause over LONGEST_WAIT is raised, not waited out).

    `stop` is an optional callable; when it turns true while waiting out a backoff, InterruptedError is raised so a
    background thread can be asked to finish instead of being killed.
    """
    for attempt in range(tries):
        try:
            return urlopen_with_certs(url, timeout=timeout, stop=stop)
        except urllib.error.HTTPError as e:
            if isinstance(e, ForgeBusy) or e.code not in (429, 503) or attempt == tries - 1:
                raise
            retry_after = e.headers.get("Retry-After", "")
            wait = min(int(retry_after) if retry_after.isdigit() else 3 * 2**attempt, LONGEST_WAIT)
            if on_wait:
                on_wait(wait)
            forge = url.startswith("https://sp-mod.com/")
            with _waiting(time.time() + wait, True) if forge else contextlib.nullcontext():
                for _ in range(int(wait * 4)):
                    if stop and stop():
                        raise InterruptedError("stopped while waiting to retry")
                    time.sleep(0.25)
