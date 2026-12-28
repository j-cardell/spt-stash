#!/usr/bin/env python3
"""SPT Stash — shared HTTPS helper so AppImage/PyInstaller bundles trust public roots."""

import math
import ssl
import time
import urllib.error
import urllib.request

import certifi

from ..version import __version__


def https_context():
    """Return an SSL context backed by certifi so bundled binaries trust the same roots."""
    return ssl.create_default_context(cafile=certifi.where())


LONGEST_WAIT = 60  # seconds a request waits out a "slow down"; when the Forge wants longer, nothing is sent until then
_quiet_until = 0.0


class ForgeBusy(urllib.error.HTTPError):
    """The Forge asked for a long pause."""

    def __init__(self, url, seconds):
        super().__init__(url, 429, "Too Many Requests", {"Retry-After": str(seconds)}, None)
        self.minutes = math.ceil(seconds / 60)

    def __str__(self):
        return f"The Forge asked us to wait about {self.minutes} minute{'s' if self.minutes != 1 else ''}."


def urlopen_with_certs(url, timeout=8):
    """Open a URL using the certifi CA bundle; falls back to system defaults on SSL errors.

    Asking again during a long pause could make it longer, so until it is over ForgeBusy is raised without asking."""
    global _quiet_until
    forge = url.startswith("https://sp-mod.com/")
    if forge and time.time() < _quiet_until:
        raise ForgeBusy(url, math.ceil(_quiet_until - time.time()))
    try:
        return _urlopen(url, timeout)
    except urllib.error.HTTPError as e:
        pause = str(e.headers.get("Retry-After", ""))
        if forge and e.code == 429 and pause.isdigit() and int(pause) > LONGEST_WAIT:
            _quiet_until = time.time() + int(pause)
            raise ForgeBusy(url, int(pause)) from e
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
            return urlopen_with_certs(url, timeout=timeout)
        except urllib.error.HTTPError as e:
            if isinstance(e, ForgeBusy) or e.code not in (429, 503) or attempt == tries - 1:
                raise
            retry_after = e.headers.get("Retry-After", "")
            wait = min(int(retry_after) if retry_after.isdigit() else 3 * 2**attempt, LONGEST_WAIT)
            if on_wait:
                on_wait(wait)
            for _ in range(int(wait * 4)):
                if stop and stop():
                    raise InterruptedError("stopped while waiting to retry")
                time.sleep(0.25)
