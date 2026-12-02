#!/usr/bin/env python3
"""SPT Stash — environment for the external programs we run (7z, strings, pgrep, xdg-open)."""

import os
import sys


def external_env():
    """Copy of os.environ with PyInstaller's LD_LIBRARY_PATH override undone.

    The AppImage/binary prepends its own temp folder to LD_LIBRARY_PATH, so a child like 7z loads the app's
    bundled (older) libstdc++ instead of the system one and dies with 'CXXABI_x not found'. PyInstaller
    saves the original value in LD_LIBRARY_PATH_ORIG, but only when one existed.
    """
    env = dict(os.environ)
    orig = env.pop("LD_LIBRARY_PATH_ORIG", None)
    if orig is not None:
        env["LD_LIBRARY_PATH"] = orig
    elif getattr(sys, "frozen", False):
        env.pop("LD_LIBRARY_PATH", None)
    return env
