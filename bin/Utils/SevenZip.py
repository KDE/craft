# -*- coding: utf-8 -*-
# copyright:
# Holger Schroeder <holger [AT] holgis [DOT] net>
# Patrick Spendrin <ps_ml [AT] gmx [DOT] de>
# Ralf Habacker <ralf.habacker [AT] freenet [DOT] de>
# Copyright Hannah von Reth <vonreth@kde.org>
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions
# are met:
# 1. Redistributions of source code must retain the above copyright
#    notice, this list of conditions and the following disclaimer.
# 2. Redistributions in binary form must reproduce the above copyright
#    notice, this list of conditions and the following disclaimer in the
#    documentation and/or other materials provided with the distribution.
#
# THIS SOFTWARE IS PROVIDED BY THE REGENTS AND CONTRIBUTORS ``AS IS'' AND
# ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
# ARE DISCLAIMED.  IN NO EVENT SHALL THE REGENTS OR CONTRIBUTORS BE LIABLE
# FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
# DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS
# OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION)
# HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT
# LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY
# OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF
# SUCH DAMAGE.

import os
import re
import subprocess
import threading
from pathlib import Path

import utils
from CraftCore import CraftCore
from Utils import Copy
from Utils.StageLogger import StageLogger

try:
    from rich.progress import (
        BarColumn,
        Progress,
        TaskProgressColumn,
        TextColumn,
        TimeRemainingColumn,
    )
except ImportError:
    pass


def locate():
    app = CraftCore.cache.findApplication("7za")
    if app and (utils.isSystemTool(app) or CraftCore.settings.getboolean("Tools", "UseSystem7zip", True)):
        return app
    appPath = CraftCore.standardDirs.craftRoot() / "dev-utils/7z" / ("7za.exe" if CraftCore.compiler.platform.isWindows else "7zz")
    if appPath.exists():
        return appPath
    return None


def _readProgress(stream, progress, task):
    tail = b""
    while chunk := stream.read1(4096):
        data = tail + chunk
        matches = re.findall(rb"(?:^|[\s\x08])(\d{1,3})%", data)
        if matches:
            progress.update(task, total=100, completed=int(matches[-1]))
        tail = data[-8:]


def _systemWithProgress(command, description, pipeProcess=None, progressFromPipe=False) -> bool:
    command = [str(x) for x in command]
    if pipeProcess:
        CraftCore.log.debug(f"executing command: {[str(x) for x in pipeProcess.args]!r} | {command!r}")
    else:
        CraftCore.log.debug(f"executing command: {command!r}")
    try:
        proc = subprocess.Popen(
            command,
            stdin=pipeProcess.stdout if pipeProcess else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if progressFromPipe else subprocess.PIPE,
        )
    except Exception as e:
        CraftCore.log.error(f"Failed to execute command: {command}: {e}")
        return False
    if pipeProcess:
        pipeProcess.stdout.close()
    progressStream, outputStream = (pipeProcess.stderr, proc.stdout) if progressFromPipe else (proc.stdout, proc.stderr)
    output = []
    reader = threading.Thread(target=lambda: output.append(outputStream.read()), daemon=True)
    reader.start()
    with Progress(
        TextColumn("[bold blue]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        TimeRemainingColumn(),
        console=utils.richConsole(),
        transient=True,
    ) as progress:
        _readProgress(progressStream, progress, progress.add_task(description, total=None))
    proc.wait()
    if pipeProcess:
        pipeProcess.wait()
    reader.join()
    log = b"".join(output).decode("utf-8", errors="backslashreplace")
    StageLogger.log(log)
    CraftCore.log.debug(log)
    if proc.returncode != 0:
        CraftCore.log.warning(log)
        CraftCore.log.info(f"Command {command} failed with exit code {proc.returncode}")
        return False
    return True


def extract(fileName, destdir, flag=None, keepSymlinksOnWindows=True, extraArgs=[]):
    ciMode = CraftCore.settings.ciMode
    utils.createDir(destdir)
    kw = {}
    progressFlags = []
    type = []
    app = locate()
    supportsProgress = not ciMode and CraftCore.cache.checkCommandOutputFor(app, "-bs")
    useRich = supportsProgress and utils.richConsole() is not None
    isTar = re.match(r"(.*\.tar.*$|.*\.tgz$)", fileName) and not fileName.endswith(".tar")
    if supportsProgress:
        progressFlags = ["-bso2", "-bsp1"]
        if not useRich:
            kw["stderr"] = subprocess.PIPE

    # allow up to 20 insane levels of symlinks
    # https://sourceforge.net/p/sevenzip/bugs/2593/
    allowSymlinks = "-snld20"

    if flag == ".7z":
        # Actually this is not needed for a normal archive.
        # But git is an exe file renamed to 7z and we need to specify the type.
        # Yes it is an ugly hack.
        type = ["-t7z"]
    if isTar:
        if progressFlags:
            progressFlags = ["-bsp2"]
        kw["pipeProcess"] = subprocess.Popen(
            [app, "x", fileName, "-so"] + extraArgs + progressFlags,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if useRich else None,
        )
        if CraftCore.compiler.platform.isWindows:
            if progressFlags:
                progressFlags = ["-bsp0"]
            command = [app, "x", "-y", "-si", f"-o{destdir}", "-ttar", allowSymlinks] + extraArgs + progressFlags
            kw["stdout"] = subprocess.DEVNULL
        else:
            tar = CraftCore.cache.findApplication("tar")
            command = [tar, "--directory", destdir, "-xf", "-"]
    else:
        command = [app, "x", "-r", "-y", f"-o{destdir}", fileName] + type + extraArgs + progressFlags

    if useRich:
        if not _systemWithProgress(command, f"Extracting {Path(fileName).name}", pipeProcess=kw.get("pipeProcess"), progressFromPipe=bool(isTar)):
            return False
    elif not utils.system(command, **kw):
        return False
    # While 7zip supports symlinks cmake 3.8.0 does not support symlinks
    if CraftCore.compiler.platform.isWindows and not keepSymlinksOnWindows:
        return Copy.replaceSymlinksWithCopies(destdir)
    return True


def compress(archive: Path, source) -> bool:
    archive = Path(archive)
    app = locate()
    kw = {}
    flags = []
    if archive.suffix in {".appxsym", ".appxupload", ".msixupload"}:
        flags.append("-tzip")
    useRich = False
    if not CraftCore.settings.ciMode and CraftCore.cache.checkCommandOutputFor(app, "-bs"):
        flags += ["-bso2", "-bsp1"]
        useRich = utils.richConsole() is not None
        if not useRich:
            kw["stderr"] = subprocess.PIPE
    if ".tar" in archive.suffixes:
        tar = CraftCore.cache.findApplication("tar")
        kw["pipeProcess"] = subprocess.Popen(
            [
                tar,
                "-cf",
                "-",
                "-C",
                source,
                ".",
            ],
            stdout=subprocess.PIPE,
        )
        command = [app, "a", "-si", archive] + flags
    else:
        command = [app, "a", "-r", archive] + flags

    if isinstance(source, list):
        command += source
    elif os.path.isfile(source):
        command += [source]
    else:
        command += [os.path.join(source, "*")]
    if useRich:
        return _systemWithProgress(command, f"Compressing {archive.name}", pipeProcess=kw.get("pipeProcess"))
    return utils.system(command, displayProgress=True, **kw)
