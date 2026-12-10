import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

import CraftTestBase
import utils
from Utils import CloneFile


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
            self.assertTrue(utils.copyFile(src, dest, linkOnly=True))
            self.assertEqual(dest.read_bytes(), data)
            if CloneFile._deviceSupport.get(dest.parent.stat().st_dev):
                with open(dest, "r+b") as f:
                    f.write(b"clone")
                self.assertEqual(src.read_bytes(), data)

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


if __name__ == "__main__":
    unittest.main()
