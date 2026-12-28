#!/usr/bin/env python3
"""SPT Stash — shared HTTPS helper so AppImage/PyInstaller bundles trust public roots."""

import ssl
import time
import urllib.error
import urllib.request

import certifi

from ..version import __version__


def https_context():
    """Return an SSL context backed by certifi so bundled binaries trust the same roots."""
    return ssl.create_default_context(cafile=certifi.where())


def urlopen_with_certs(url, timeout=8):
    """Open a URL using the certifi CA bundle; falls back to system defaults on SSL errors."""
    headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)", "Referer": "https://sp-mod.com/"}
    if url.startswith("https://sp-mod.com/api/"):  # the API asks apps to say who they are
        headers = {"User-Agent": f"SPT-Stash/{__version__}", "Accept": "application/json"}
    req = urllib.request.Request(url, headers=headers)
    try:
        return urllib.request.urlopen(req, context=https_context(), timeout=timeout)
    except ssl.SSLError:
        return urllib.request.urlopen(req, timeout=timeout)


def urlopen_retry(url, timeout=8, tries=4, on_wait=None, stop=None):
    """urlopen_with_certs that backs off on HTTP 429/503, honoring Retry-After (capped at 60s).

    `stop` is an optional callable; when it turns true while waiting out a backoff, InterruptedError is raised so a
    background thread can be asked to finish instead of being killed.
    """
    for attempt in range(tries):
        try:
            return urlopen_with_certs(url, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503) or attempt == tries - 1:
                raise
            retry_after = e.headers.get("Retry-After", "")
            wait = min(int(retry_after) if retry_after.isdigit() else 3 * 2**attempt, 60)
            if on_wait:
                on_wait(wait)
            for _ in range(int(wait * 4)):
                if stop and stop():
                    raise InterruptedError("stopped while waiting to retry")
                time.sleep(0.25)
