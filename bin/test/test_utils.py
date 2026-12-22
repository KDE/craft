import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import CraftTestBase
import utils
from CraftCompiler import CraftCompiler
from CraftCore import CraftCore
from Utils import CloneFile, Copy


class UtilsTest(CraftTestBase.CraftTestBase):
    def test_splitVCSUrl(self):
        result = utils.splitVCSUrl("git://servername:path.git|4.5branch|v4.5.1")
        self.assertEqual(result, ["git://servername:path.git", "4.5branch", "v4.5.1"])

        result = utils.splitVCSUrl("git://servername:path.git||v4.5.1")
        self.assertEqual(result, ["git://servername:path.git", "", "v4.5.1"])

        # simple https url
        result = utils.splitVCSUrl("https://invent.kde.org/packaging/craft-blueprints-kde")
        self.assertEqual(result, ["https://invent.kde.org/packaging/craft-blueprints-kde", "", ""])

        # same with .git suffix
        result = utils.splitVCSUrl("https://invent.kde.org/packaging/craft-blueprints-kde.git")
        self.assertEqual(result, ["https://invent.kde.org/packaging/craft-blueprints-kde.git", "", ""])

        # https url with branch
        result = utils.splitVCSUrl("https://invent.kde.org/packaging/craft-blueprints-kde|something123|")
        self.assertEqual(result, ["https://invent.kde.org/packaging/craft-blueprints-kde", "something123", ""])

        # same with .git suffix
        result = utils.splitVCSUrl("https://invent.kde.org/packaging/craft-blueprints-kde.git|something123|")
        self.assertEqual(result, ["https://invent.kde.org/packaging/craft-blueprints-kde.git", "something123", ""])

        # https url with branch containing a slash
        result = utils.splitVCSUrl("https://invent.kde.org/packaging/craft-blueprints-kde|work/something123|")
        self.assertEqual(result, ["https://invent.kde.org/packaging/craft-blueprints-kde", "work/something123", ""])

        # same with .git suffix
        result = utils.splitVCSUrl("https://invent.kde.org/packaging/craft-blueprints-kde.git|work/something123|")
        self.assertEqual(result, ["https://invent.kde.org/packaging/craft-blueprints-kde.git", "work/something123", ""])

        # simple ssh url
        result = utils.splitVCSUrl("git@invent.kde.org:sysadmin/ci-utilities.git")
        self.assertEqual(result, ["git@invent.kde.org:sysadmin/ci-utilities.git", "", ""])

        # simple ssh url with branch
        result = utils.splitVCSUrl("git@invent.kde.org:sysadmin/ci-utilities.git|something123|")
        self.assertEqual(result, ["git@invent.kde.org:sysadmin/ci-utilities.git", "something123", ""])

        # simple ssh url with branch containing a slash
        result = utils.splitVCSUrl("git@invent.kde.org:sysadmin/ci-utilities.git|work/something123|")
        self.assertEqual(result, ["git@invent.kde.org:sysadmin/ci-utilities.git", "work/something123", ""])

    def test_clone(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src.bin"
            dest = Path(tmp) / "dest.bin"
            data = os.urandom(1 << 20)
            src.write_bytes(data)
            if not CloneFile.clone(src, dest):
                self.assertFalse(dest.exists())
                self.skipTest(f"{tmp} doesn't support clones")
            self.assertEqual(dest.read_bytes(), data)
            self.assertEqual(os.stat(src).st_mtime, os.stat(dest).st_mtime)
            with open(dest, "r+b") as f:
                f.write(b"clone")
            self.assertEqual(src.read_bytes(), data)

    def test_copyFileIsIndependentWhenCloned(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src.bin"
            dest = Path(tmp) / "sub" / "dest.bin"
            data = os.urandom(1 << 20)
            src.write_bytes(data)
            self.assertTrue(Copy.copyFile(src, dest, linkOnly=True))
            self.assertEqual(dest.read_bytes(), data)
            if CloneFile._deviceSupport.get(dest.parent.stat().st_dev):
                with open(dest, "r+b") as f:
                    f.write(b"clone")
                self.assertEqual(src.read_bytes(), data)

    def test_copyDir(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            dest = Path(tmp) / "dest"
            outside = Path(tmp) / "outside"
            outside.write_bytes(b"outside")
            (src / "bin").mkdir(parents=True)
            (src / "share" / "doc").mkdir(parents=True)
            (src / "bin" / "app").write_bytes(b"app")
            (src / "bin" / "case").write_bytes(b"case")
            (src / "bin" / "replaced-link").write_bytes(b"file")
            (src / "share" / "doc" / "readme").write_bytes(b"readme")
            (dest / "bin").mkdir(parents=True)
            (dest / "bin" / "app").write_bytes(b"old")
            (dest / "bin" / "CASE").write_bytes(b"old")
            (dest / "bin" / "other").write_bytes(b"other")
            hasLinks = True
            try:
                os.symlink("app", src / "bin" / "app-link")
                os.symlink("share", src / "share-link", target_is_directory=True)
                os.symlink(outside, dest / "bin" / "replaced-link")
            except OSError:
                hasLinks = False

            copied = []
            with self.assertLogs(CraftCore.log, level="WARNING") as logs:
                self.assertTrue(Copy.copyDir(src, dest, copiedFiles=copied))
            self.assertTrue(any("Overriding" in line and "app" in line for line in logs.output))

            self.assertEqual((dest / "bin" / "app").read_bytes(), b"app")
            self.assertEqual((dest / "bin" / "case").read_bytes(), b"case")
            self.assertEqual((dest / "bin" / "other").read_bytes(), b"other")
            self.assertEqual((dest / "share" / "doc" / "readme").read_bytes(), b"readme")
            expected = {dest / "bin" / "app", dest / "bin" / "case", dest / "bin" / "replaced-link", dest / "share" / "doc" / "readme"}
            if hasLinks:
                self.assertEqual(os.readlink(dest / "bin" / "app-link"), "app")
                self.assertEqual(os.readlink(dest / "share-link"), "share")
                self.assertFalse((dest / "bin" / "replaced-link").is_symlink())
                self.assertEqual(outside.read_bytes(), b"outside")
                expected |= {dest / "bin" / "app-link", dest / "share-link"}
            self.assertEqual((dest / "bin" / "replaced-link").read_bytes(), b"file")
            self.assertEqual({Path(f) for f in copied}, expected)
            self.assertTrue(all(isinstance(f, str) for f in copied))

            self.assertTrue(Copy.copyDir(src, dest))
            self.assertEqual((dest / "bin" / "app").read_bytes(), b"app")
            self.assertFalse(Copy.copyDir(Path(tmp) / "missing", dest))

    def test_cloneDoesntTouchAnExistingFile(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src.bin"
            dest = Path(tmp) / "dest.bin"
            src.write_bytes(b"src")
            dest.write_bytes(b"dest")
            CloneFile._deviceSupport.pop(dest.parent.stat().st_dev, None)
            try:
                CloneFile.clone(src, dest)
            except FileExistsError:
                pass
            self.assertEqual(dest.read_bytes(), b"dest")

    def test_groupByKeys(self):
        items = [("a", 1), ("b", 2), ("c", 1), ("d", 3), ("e", 2), ("f", 4)]
        self.assertEqual(utils.groupByKeys(items, lambda x: [x[1]]), [[("a", 1), ("c", 1)], [("b", 2), ("e", 2)], [("d", 3)], [("f", 4)]])
        merged = utils.groupByKeys(["a1", "b2", "c3", "a2"], lambda x: [x[0], x[1]])
        self.assertEqual(sorted(map(sorted, merged)), [["a1", "a2", "b2"], ["c3"]])

    def test_runPerHardLinkGroup(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "a").write_text("a")
            os.link(tmp / "a", tmp / "a-link")
            os.link(tmp / "a", tmp / "a-link2")
            (tmp / "b").write_text("b")
            active = {}
            overlaps = []
            parallel = threading.Barrier(2, timeout=5)
            lock = threading.Lock()

            def func(path):
                key = utils.fileIdentity(path)
                with lock:
                    if active.get(key):
                        overlaps.append(path)
                    active[key] = True
                if path.name in {"a", "b"}:
                    parallel.wait()
                time.sleep(0.05)
                with lock:
                    active[key] = False
                return path.name != "b"

            paths = [tmp / "a", tmp / "a-link", tmp / "b", tmp / "a-link2"]
            self.assertFalse(utils.runPerHardLinkGroup(func, paths))
            self.assertEqual(overlaps, [])
            self.assertTrue(utils.runPerHardLinkGroup(lambda path: True, paths))

    def test_configureFile(self):
        with tempfile.TemporaryDirectory() as tmp:
            template = Path(tmp) / "test.in"
            out = Path(tmp) / "out/test"
            template.write_text("a=@A@\nb=@B@\n", encoding="utf-8")
            self.assertTrue(utils.configureFile(template, out, {"A": "ä", "B": 1}, atOnly=True))
            self.assertEqual(out.read_text(encoding="utf-8"), "a=ä\nb=1\n")
            os.utime(out, (1, 1))
            self.assertTrue(utils.configureFile(template, out, {"A": "ä", "B": 1}, atOnly=True))
            self.assertEqual(out.stat().st_mtime, 1)
            self.assertTrue(utils.configureFile(template, out, {"A": "ä", "B": 2}, atOnly=True))
            self.assertNotEqual(out.stat().st_mtime, 1)
            self.assertEqual(out.read_text(encoding="utf-8"), "a=ä\nb=2\n")

    def _createShim(self, architecture, helpText="--arch arch"):
        with tempfile.TemporaryDirectory() as tmp:
            shim = Path(tmp) / "shim"
            shim.write_text("old", encoding="utf-8")
            with (
                mock.patch.object(CraftCore.cache, "findApplication", return_value=Path("kshimgen")),
                mock.patch.object(utils.subprocess, "run", return_value=mock.Mock(stdout=helpText)) as run,
                mock.patch.object(utils, "system", return_value=True) as system,
            ):
                result = utils.createShim(shim, "target", architecture=architecture)
            return result, run.called, system.call_args.args[0] if system.called else None, shim.exists()

    def _foreignArchitecture(self):
        if CraftCore.compiler.platform.isMacOS:
            self.skipTest("The shims are universal binaries")
        architectures = CraftCompiler.Architecture
        used = {CraftCore.compiler.architecture.key, CraftCore.compiler.hostArchitecture.key}
        return next(a for a in (architectures.arm64, architectures.x86_64, architectures.x86_32) if a.key not in used)

    def test_createShimDefaultArchitecture(self):
        compiler = CraftCore.compiler
        native = compiler.hostArchitecture if compiler.isCrossCompiling else compiler.architecture
        for architecture in (None, native):
            result, helpCalled, command, _ = self._createShim(architecture, helpText="")
            self.assertTrue(result)
            self.assertFalse(helpCalled)
            self.assertNotIn("--arch", command)

    def test_createShimForeignArchitecture(self):
        architecture = self._foreignArchitecture()
        result, _, command, _ = self._createShim(architecture)
        self.assertTrue(result)
        self.assertEqual(command[command.index("--arch") + 1], architecture.name)
        self.assertLess(command.index("--arch"), command.index("--"))

    def test_createShimForeignArchitectureUnsupported(self):
        result, _, command, shimExists = self._createShim(self._foreignArchitecture(), helpText="--keep-argv0")
        self.assertFalse(result)
        self.assertIsNone(command)
        self.assertTrue(shimExists)


if __name__ == "__main__":
    unittest.main()
