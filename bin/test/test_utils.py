import os
import tempfile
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


if __name__ == "__main__":
    unittest.main()
