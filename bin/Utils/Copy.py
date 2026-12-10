# SPDX-License-Identifier: BSD-2-Clause
# SPDX-FileCopyrightText: Holger Schroeder <holger [AT] holgis [DOT] net>
# SPDX-FileCopyrightText: Patrick Spendrin <ps_ml [AT] gmx [DOT] de>
# SPDX-FileCopyrightText: Ralf Habacker <ralf.habacker [AT] freenet [DOT] de>
# SPDX-FileCopyrightText: Hannah von Reth <vonreth@kde.org>

import ctypes
import functools
import glob
import os
import shutil
from pathlib import Path
from typing import Optional

from CraftCore import CraftCore
from CraftOS.osutils import OsUtils
from Utils import CloneFile


def _createDir(path):
    if not os.path.lexists(path):
        CraftCore.log.debug(f"creating directory {path}")
        os.makedirs(path)
    return True


def copyFile(
    src: Path,
    dest: Path,
    linkOnly=CraftCore.settings.getboolean("General", "UseHardlinks", False),
):
    """copy file from src to dest"""
    CraftCore.log.debug("copy file from %s to %s" % (src, dest))
    src = Path(src)
    dest = Path(dest)
    if dest.is_dir():
        dest = dest / src.name
    else:
        _createDir(dest.parent)
    if os.path.lexists(dest):
        CraftCore.log.warning(f"Overriding:\t{dest} with\n\t\t{src}")
        if src == dest:
            CraftCore.log.error(f"Can't copy a file into itself {src}=={dest}")
            return False
        OsUtils.rm(dest, True)
    # don't link to links, hardlinks and clones can't cross file systems (e.g. docker bind mounts)
    if not os.path.islink(src) and src.stat().st_dev == dest.parent.stat().st_dev:
        if CraftCore.settings.getboolean("General", "UseClones", True) and CloneFile.clone(src, dest):
            return True
        if linkOnly:
            try:
                os.link(src, dest)
                return True
            except:
                CraftCore.log.warning(f"Failed to create hardlink {dest} for {src}")
    try:
        shutil.copy2(src, dest, follow_symlinks=False)
    except PermissionError as e:
        if CraftCore.compiler.platform.isWindows and dest.exists():
            return OsUtils.rm(dest) and copyFile(src, dest)
        else:
            raise e
    except Exception as e:
        CraftCore.log.error(f"Failed to copy file:\n{src} to\n{dest}", exc_info=e)
        return False
    return True


def copyDir(
    srcdir,
    destdir,
    linkOnly=CraftCore.settings.getboolean("General", "UseHardlinks", False),
    copiedFiles=None,
):
    """copy directory from srcdir to destdir"""
    CraftCore.log.debug("copyDir called. srcdir: %s, destdir: %s" % (srcdir, destdir))

    srcdir = str(Path(srcdir))
    if not os.path.exists(srcdir):
        CraftCore.log.warning(f"copyDir called. srcdir: {srcdir} does not exists")
        return False
    destdir = str(Path(destdir))
    useClones = CraftCore.settings.getboolean("General", "UseClones", True)
    try:
        return _copyDirContent(srcdir, destdir, linkOnly, useClones, copiedFiles)
    except Exception as e:
        CraftCore.log.error(f"Failed to copy dir:\n{srcdir} to\n{destdir}", exc_info=e)
        return False


def _copyDirContent(srcdir: str, destdir: str, linkOnly: bool, useClones: bool, copiedFiles: Optional[list[str]]) -> bool:
    os.makedirs(destdir, exist_ok=True)
    destDevice = os.stat(destdir).st_dev
    cloneDevice = destDevice if os.stat(srcdir).st_dev == destDevice else None
    with os.scandir(srcdir) as scan:
        for entry in scan:
            dest = os.path.join(destdir, entry.name)
            isLink = entry.is_symlink()
            if entry.is_dir() and not isLink:
                if not _copyDirContent(entry.path, dest, linkOnly, useClones, copiedFiles):
                    return False
                continue
            try:
                _copyNewFile(entry.path, dest, isLink, cloneDevice, linkOnly, useClones)
            except OSError:
                if not copyFile(entry.path, dest, linkOnly=linkOnly):
                    return False
            if copiedFiles is not None:
                copiedFiles.append(dest)
    return True


def _copyNewFile(src: str, dest: str, isLink: bool, cloneDevice: Optional[int], linkOnly: bool, useClones: bool) -> None:
    if isLink:
        shutil.copy2(src, dest, follow_symlinks=False)
        return
    if cloneDevice is not None:
        if useClones and CloneFile.clone(src, dest, cloneDevice):
            return
        if linkOnly:
            try:
                os.link(src, dest)
                return
            except FileExistsError:
                raise
            except OSError:
                CraftCore.log.warning(f"Failed to create hardlink {dest} for {src}")
    _copyFileExclusive(src, dest)


@functools.cache
def _kernel32():
    return ctypes.WinDLL("kernel32", use_last_error=True)


def _copyFileExclusive(src: str, dest: str) -> None:
    if CraftCore.compiler.hostPlatform.isWindows:
        if not _kernel32().CopyFileW(src, dest, True):
            raise ctypes.WinError(ctypes.get_last_error())
        return
    with open(src, "rb") as s, open(dest, "xb") as d:
        try:
            shutil.copyfileobj(s, d, 1 << 20)
        except BaseException:
            d.close()
            os.unlink(dest)
            raise
    shutil.copystat(src, dest)


def globCopyDir(
    srcDir: str,
    destDir: str,
    pattern: list[str],
    linkOnly=CraftCore.settings.getboolean("General", "UseHardlinks", False),
) -> bool:
    files = []
    for p in pattern:
        files.extend(glob.glob(os.path.join(srcDir, p), recursive=True))
    for f in files:
        if not copyFile(f, os.path.join(destDir, os.path.relpath(f, srcDir)), linkOnly=linkOnly):
            return False
    return True


def replaceSymlinksWithCopies(path, _replaceDirs=False):
    assert CraftCore.compiler.platform.isWindows

    def resolveLink(path):
        while os.path.islink(path):
            toReplace = os.readlink(path)
            if not os.path.isabs(toReplace):
                path = os.path.join(os.path.dirname(path), toReplace)
            else:
                path = toReplace
        return path

    # symlinks to dirs are resolved after we resolved the files
    dirsToResolve = []
    ok = True
    for root, _, files in os.walk(path):
        for svg in files:
            if not ok:
                return False
            path = os.path.join(root, svg)
            if os.path.islink(path):
                toReplace = resolveLink(path)
                if not os.path.exists(toReplace):
                    CraftCore.log.error(f"Resolving {path} failed: {toReplace} does not exists.")
                    continue
                if toReplace != path:
                    if os.path.isdir(toReplace):
                        if not _replaceDirs:
                            dirsToResolve.append(path)
                        else:
                            os.unlink(path)
                            ok = copyDir(toReplace, path)
                    else:
                        os.unlink(path)
                        ok = copyFile(toReplace, path)
    while dirsToResolve:
        d = dirsToResolve.pop()
        if not os.path.exists(resolveLink(d)):
            CraftCore.log.warning(f"Delay replacement of {d}")
            dirsToResolve.append(d)
            continue
        if not replaceSymlinksWithCopies(os.path.dirname(d), _replaceDirs=True):
            return False
    return True
