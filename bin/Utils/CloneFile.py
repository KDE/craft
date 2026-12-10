# SPDX-License-Identifier: BSD-2-Clause
# SPDX-FileCopyrightText: 2026 Hannah von Reth <vonreth@kde.org>
"""Copy-on-write clones of files on file systems that support them.

A clone shares its data blocks with the source like a hard link, but it is an
independent file: writing to one of them doesn't change the other.

Supported:
    Windows 11 24H2 and newer: ReFS (e.g. a Dev Drive), CopyFile clones there
    Linux: btrfs, XFS, bcachefs and others supporting the FICLONE ioctl
    macOS: APFS via clonefile()
"""

import ctypes
import errno
import functools
import os
import shutil
import sys
from pathlib import Path

from CraftCore import CraftCore

_deviceSupport: dict[int, bool] = {}

_UNSUPPORTED_ERRNOS = {
    errno.EOPNOTSUPP,
    getattr(errno, "ENOTSUP", errno.EOPNOTSUPP),
    errno.ENOTTY,
    errno.ENOSYS,
    errno.EXDEV,
    errno.EINVAL,
}


@functools.cache
def _kernel32():
    return ctypes.WinDLL("kernel32", use_last_error=True)


def _windowsVolumeSupportsClones(path: Path) -> bool:
    from ctypes import wintypes

    # CopyFile only clones on ReFS since Windows 11 24H2
    if sys.getwindowsversion().build < 26100:
        return False
    kernel32 = _kernel32()
    volume = ctypes.create_unicode_buffer(32768)
    if not kernel32.GetVolumePathNameW(str(path), volume, len(volume)):
        return False
    flags = wintypes.DWORD()
    if not kernel32.GetVolumeInformationW(volume.value, None, 0, None, None, ctypes.byref(flags), None, 0):
        return False
    FILE_SUPPORTS_BLOCK_REFCOUNTING = 0x08000000
    return bool(flags.value & FILE_SUPPORTS_BLOCK_REFCOUNTING)


def _cloneWindows(src: Path, dest: Path) -> None:
    if not _kernel32().CopyFileW(str(src), str(dest), True):
        raise ctypes.WinError(ctypes.get_last_error())


def _cloneLinux(src: Path, dest: Path) -> None:
    import fcntl

    FICLONE = 0x40049409
    with open(src, "rb") as s, open(dest, "xb") as d:
        try:
            fcntl.ioctl(d.fileno(), FICLONE, s.fileno())
        except OSError:
            d.close()
            os.unlink(dest)
            raise
    shutil.copystat(src, dest, follow_symlinks=False)


@functools.cache
def _libc():
    return ctypes.CDLL(None, use_errno=True)


def _cloneMac(src: Path, dest: Path) -> None:
    libc = _libc()
    CLONE_NOFOLLOW = 0x0001
    if libc.clonefile(os.fsencode(src), os.fsencode(dest), CLONE_NOFOLLOW) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def clone(src: Path, dest: Path) -> bool:
    """Clone the regular file src to dest, which must not exist yet.

    Returns False if the file system doesn't support clones, the caller then has to copy or link the file.
    Raises FileExistsError if dest exists.
    """
    src = Path(src)
    dest = Path(dest)
    device = dest.parent.stat().st_dev
    if sys.platform == "win32":
        if device not in _deviceSupport:
            _deviceSupport[device] = _windowsVolumeSupportsClones(dest.parent)
        impl = _cloneWindows
    elif sys.platform == "linux":
        impl = _cloneLinux
    elif sys.platform == "darwin":
        impl = _cloneMac
    else:
        return False
    if not _deviceSupport.get(device, True):
        return False
    try:
        impl(src, dest)
    except FileExistsError:
        raise
    except OSError as e:
        if e.errno in _UNSUPPORTED_ERRNOS:
            CraftCore.log.debug(f"Cloning isn't supported on the volume of {dest}, falling back: {e}")
            _deviceSupport[device] = False
        else:
            CraftCore.log.debug(f"Failed to clone {src} to {dest}: {e}")
        return False
    _deviceSupport[device] = True
    return True
