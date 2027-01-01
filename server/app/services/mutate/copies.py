"""
Copies of the checkout that share its disk blocks. On APFS (macOS) ``clonefile(2)`` makes a file, or a whole folder in one
call, whose blocks are the original's until one side writes, so a copy costs almost no disk and little time. A write
to a clone never reaches the original. Anywhere else, and wherever the call fails (another volume, another file
system), srcly copies the bytes as before. ``SRCLY_MUTATE_COPY=bytes`` always copies the bytes.
"""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import stat
import sys
import threading
import time
from pathlib import Path

NOFOLLOW = 1  # CLONE_NOFOLLOW
SPARE = "spare"  # the scratch folder's copy that no test ever runs in
# Flags a clone may keep. Any other one (locked, append-only, a file whose bytes are in the cloud) would stop srcly
# writing a mutant or removing the copy, so that file is copied byte by byte, which drops its flags.
PLAIN = (getattr(stat, "UF_NODUMP", 1) | getattr(stat, "UF_HIDDEN", 0x8000) | getattr(stat, "UF_COMPRESSED", 0x20)
         | getattr(stat, "UF_TRACKED", 0x40))
_call = None


def _clonefile():
    global _call
    if _call is None:
        _call = False
        if sys.platform == "darwin":
            fn = getattr(ctypes.CDLL(None, use_errno=True), "clonefile", None)
            if fn is not None:
                fn.argtypes, fn.restype = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32), ctypes.c_int
                _call = fn
    return _call


def clone(src: Path | str, dst: Path | str) -> bool:
    """``dst`` as a clone of the file or folder ``src``; False, with nothing made, where the system cannot."""
    fn = None if os.environ.get("SRCLY_MUTATE_COPY") == "bytes" else _clonefile()
    return bool(fn) and fn(os.fsencode(src), os.fsencode(dst), NOFOLLOW) == 0


def copy_file(src: Path | str, dst: Path | str) -> None:
    """``shutil.copy`` of a plain file, by clone where it can. The time is now, as for a copy: macOS empties its temp
    folder of files by age, and a tool that caches by mtime must not take the copy for the checkout's file."""
    st = os.stat(src)
    if stat.S_IMODE(st.st_mode) & 0o7000 or getattr(st, "st_flags", 0) & ~PLAIN or not clone(src, dst):
        shutil.copy(src, dst)
    else:
        os.utime(dst, follow_symlinks=False)


class Spare:
    """
    A clone of the run's copy, taken before anything runs in it, which every further copy is cloned from: the same
    checkout, at the same moment. A link that names the copy by its absolute path names the new one. The folder around
    it is closed while tests run, so that a test which changes files beside its own copy does not change this one.
    """

    def __init__(self, copy: Path, folder: Path) -> None:
        self.copy, self.around, self.folder = str(copy), folder, folder / "repo"
        self.lock = threading.Lock()
        self.around.mkdir()
        self.links: list[tuple[str, str]] | None = None  # (path in the copy, target) of each link that names the copy
        t = time.perf_counter()
        self.ok = clone(copy, self.folder)
        self.secs = time.perf_counter() - t  # what each further copy costs, when ok
        self.around.chmod(0)

    def another(self, dest: Path) -> bool:
        """``dest`` as one more copy; False, with nothing made, when it cannot be cloned."""
        if not self.ok:
            return False
        with self.lock:
            self.around.chmod(0o700)
            try:
                if not clone(self.folder, dest):
                    return False
                if self.links is None:
                    self.links = list(self._own_links())
            finally:
                self.around.chmod(0)
        own = re.compile(re.escape(self.copy) + f"(?=[/{os.pathsep}]|$)")
        for rel, target in self.links:
            os.unlink(dest / rel)
            os.symlink(own.sub(lambda _: str(dest), target), dest / rel)
        return True

    def _own_links(self):
        for at, folders, files in os.walk(self.folder):
            for name in (*folders, *files):
                p = os.path.join(at, name)
                if os.path.islink(p) and self.copy in (target := os.readlink(p)):
                    yield os.path.relpath(p, self.folder), target
