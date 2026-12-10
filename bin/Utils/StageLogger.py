# -*- coding: utf-8 -*-
# SPDX-License-Identifier: BSD-2-Clause
# SPDX-FileCopyrightText: 2023 Hannah von Reth <vonreth@kde.org>

import io
import sys
import tempfile
import threading
from contextlib import contextmanager, nullcontext

from CraftCore import CraftCore


class StageLogger(object):
    ActiveLogs = []  # type: list[StageLogger]
    _writeLock = threading.Lock()
    _threadLogs = threading.local()

    def __init__(self, name: str, buffered: bool = False, outputOnFailure: bool = False):
        self.__logFile: io.TextIOBase = None
        self._logPath = (CraftCore.standardDirs.logDir() / name).with_suffix(".log")
        self.buffered = buffered
        # a log might be buffered but we want to persist it once we finished writing it
        self.persistBufferOnClose = False
        self.outputOnFailure = outputOnFailure
        if not self._logPath.parent.exists():
            self._logPath.parent.mkdir(parents=True)
        # delete previous log
        if self._logPath.exists():
            self._logPath.unlink()

    def __open(self, mode):
        assert not self.__logFile
        if not self.buffered:
            self.__logFile = self._logPath.open(mode, encoding="UTF-8", newline="\n")
        else:
            # write 10 mb to ram then use a file
            self.__logFile = tempfile.SpooledTemporaryFile(mode=mode, max_size=10000000, encoding="UTF-8", newline="\n")

    def write(self, s: str):
        # only create the log file if anything is written
        if not self.__logFile:
            self.__open("wt+")
        self.__logFile.write(s)

    def dump(self):
        if self.__logFile:
            pos = self.__logFile.tell()
            maxData = StageLogger.outputOnFailureLimit()
            if maxData and pos > maxData:
                # the log file itself is kept complete and is usually archived by the ci
                self.__logFile.seek(pos - maxData)

                # the first line might be truncated, skip it
                discarded = self.__logFile.readline()

                hint = f", the full log is at {self._logPath}" if not self.buffered or self.persistBufferOnClose else ""
                CraftCore.log.info(f"Showing the last {maxData-len(discarded)}b of {pos}b {hint}")
            else:
                self.__logFile.seek(0)

            for line in self.__logFile:
                # truncate the stage log as CI's might drop the essential part of the log if its too big
                sys.stdout.write(line)
            assert self.__logFile.tell() == pos
            self.__logFile.seek(pos)

    @staticmethod
    def activeLogs() -> list["StageLogger"]:
        return getattr(StageLogger._threadLogs, "logs", StageLogger.ActiveLogs)

    @staticmethod
    @contextmanager
    def separateThreadLogs():
        StageLogger._threadLogs.logs = []
        try:
            yield
        finally:
            del StageLogger._threadLogs.logs

    def __enter__(self):
        activeLogs = StageLogger.activeLogs()
        if activeLogs:
            activeLog = activeLogs[-1]
            # TODO
            # close non active log, this allow packaging the log on Windows
            if activeLog.__logFile and not activeLog.buffered:
                activeLog.__logFile.close()
                activeLog.__logFile = None
        activeLogs.append(self)
        return self

    def __exit__(self, exc_type, exc_value, trback):
        activeLogs = StageLogger.activeLogs()
        activeLogs.remove(self)
        if self.__logFile:
            if activeLogs:
                # append to parent log
                activeLog = activeLogs[-1]
                if not activeLog.buffered:
                    activeLog.__open("at+")
                line = "*" * CraftCore.debug.lineWidth
                activeLog.write(f"\n{line}\n{self._logPath.name}\n{line}\n")
                self.__logFile.seek(0)
                with self._logPath.open("wt") if self.persistBufferOnClose else nullcontext() as persistBufferLog:
                    while chunk := self.__logFile.read(1024):
                        activeLog.write(chunk)
                        if self.persistBufferOnClose:
                            persistBufferLog.write(chunk)
            self.__logFile.close()

    @staticmethod
    def log(s: str):
        activeLogs = StageLogger.activeLogs()
        if activeLogs:
            with StageLogger._writeLock:
                activeLogs[-1].write(s)

    @staticmethod
    def logLine(s: str):
        StageLogger.log(f"{s}\n{'=' * CraftCore.debug.lineWidth}\n")

    @staticmethod
    def outputOnFailureLimit() -> int:
        # 1MB
        return int(CraftCore.settings.get("ContinuousIntegration", "OutputOnFailureLimit", 1000000))

    @staticmethod
    def isOutputOnFailure():
        activeLogs = StageLogger.activeLogs()
        if activeLogs and activeLogs[-1].outputOnFailure:
            return True
        return CraftCore.settings.getboolean("ContinuousIntegration", "OutputOnFailure", False)
