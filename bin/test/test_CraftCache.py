# -*- coding: utf-8 -*-
# SPDX-License-Identifier: BSD-2-Clause
# SPDX-FileCopyrightText: 2026 Hannah von Reth <vonreth@kde.org>
import os
import stat
import tempfile
import unittest
from pathlib import Path

import CraftTestBase
from CraftCore import CraftCore
from CraftOS.osutils import OsUtils
from Utils.CraftCache import CraftCache


class CraftCacheTest(CraftTestBase.CraftTestBase):
    def createApp(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        if OsUtils.isWin():
            path = path.with_suffix(".exe")
        path.write_text("")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path

    def test_whichResolvesRelativeToCraftRoot(self):
        root = CraftCore.standardDirs.craftRoot()
        app = self.createApp(root / "tools" / "craft-test-app")
        with tempfile.TemporaryDirectory() as cwd:
            self.createApp(Path(cwd) / "tools" / "craft-test-app")
            oldCwd = os.getcwd()
            os.chdir(cwd)
            try:
                self.assertEqual(Path(CraftCache._which("craft-test-app", "tools")), app)
                self.assertEqual(Path(CraftCache._which(os.path.join("tools", "craft-test-app"), None)), app)
                self.assertEqual(Path(os.getcwd()).resolve(), Path(cwd).resolve())
            finally:
                os.chdir(oldCwd)

    def test_whichUsesAbsolutePaths(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = self.createApp(Path(tmp) / "craft-test-app")
            self.assertEqual(Path(CraftCache._which("craft-test-app", tmp)), app)
            self.assertEqual(Path(CraftCache._which("craft-test-app", Path(tmp))), app)
            self.assertEqual(Path(CraftCache._which(str(app), None)), app)
            self.assertIsNone(CraftCache._which("craft-test-app", ""))


if __name__ == "__main__":
    unittest.main()
