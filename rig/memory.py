"""Keep the rig program small on a Pi with 512 MB.

On 12 Dec 2026 the rig ran out of memory after ten hours. Nothing was being kept by mistake: measuring a photo
borrows over 100 MB, and Linux's memory allocator keeps freed memory in separate pools, up to 8 per processor
core, handed out to threads at random. With the phone page and the measuring each starting threads all night,
more and more pools ended up holding a photo's worth. A replay of 40 frames held 480 MB; with two pools, and freed
memory handed back after each photo, it stays at about 110 MB. On systems other than Linux these do nothing."""
from __future__ import annotations

import ctypes
import sys

_M_ARENA_MAX = -8       # glibc malloc.h


def _libc():
    if not sys.platform.startswith("linux"):
        return None
    try:
        return ctypes.CDLL("libc.so.6")
    except OSError:
        return None


def limit_pools(n: int = 2) -> bool:
    """Call once at the start, before any threads."""
    try:
        return bool(_libc().mallopt(_M_ARENA_MAX, n))
    except AttributeError:
        return False


def give_back() -> bool:
    """Return freed memory to the system (a few milliseconds)."""
    try:
        _libc().malloc_trim(0)
        return True
    except AttributeError:
        return False
