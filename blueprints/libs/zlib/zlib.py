# -*- coding: utf-8 -*-
import os
import re
from pathlib import Path

import info
import utils
from CraftCore import CraftCore
from Package.AutoToolsPackageBase import AutoToolsPackageBase
from Package.BinaryPackageBase import BinaryPackageBase
from Package.CMakePackageBase import CMakePackageBase
from Utils import CraftHash
from Utils.Arguments import Arguments


class subinfo(info.infoclass):
    def setTargets(self):
        self.description = "The zlib compression and decompression library"
        self.webpage = "https://www.zlib.net"
        self.releaseManagerId = 5303

        for ver in ["1.3", "1.3.1", "1.3.2", "1.4"]:
            self.targets[ver] = f"https://github.com/madler/zlib/releases/download/v{ver}/zlib-{ver}.tar.xz"
            self.targetInstSrc[ver] = f"zlib-{ver}"
        self.patchToApply["1.3"] = [
            ("zlib-1.2.12-20220404.diff", 1),
            (
                # don't conditonlessly define Z_HAVE_UNISTD_H
                "zlib-1.2.12-20220503.diff",
                1,
            ),
        ]
        self.patchToApply["1.3.1"] = [
            ("zlib-1.2.12-20220404.diff", 1),
            (
                # don't conditonlessly define Z_HAVE_UNISTD_H
                "zlib-1.2.12-20220503.diff",
                1,
            ),
            # use the same dll name with mingw and msvc
            # this allows using zlib in prebuilt libraries like gpg
            ("zlib-1.3.1-20240818.diff", 1),
        ]

        self.patchToApply["1.3.2"] = [
            (".1.3.2/zlib-1.3.2-0001-don-t-conditonlessly-define-Z_HAVE_UNISTD_H.patch", 1),
            (".1.3.2/zlib-1.3.2-0002-zlib-library-name-needs-to-be-zlib-on-Windows-for-co.patch", 1),
            (".1.3.2/zlib-1.3.2-0003-special-handling-of-lib-prefix-for-mingw.patch", 1),
            (".1.3.2/zlib-1.3.2-0004-do-not-set-library-debug-postfix.patch", 1),
            (".1.3.2/zlib-1.3.2-0005-chore-really-goes-back-to-zlib1.dll-name.patch", 1),
            (".1.3.2/zlib-1.3.2-gzwrite.patch", 1),
        ]
        self.patchLevel["1.3.2"] = 2

        self.patchToApply["1.4"] = [
            (".1.4/zlib-1.4-0001-don-t-conditonlessly-define-Z_HAVE_UNISTD_H.patch", 1),
            (".1.4/zlib-1.4-0002-do-not-set-library-debug-postfix.patch", 1),
            (".1.4/zlib-1.4-0003-Name-the-shared-library-zlib1-on-Windows.patch", 1),
        ]
        self.patchLevel["1.4"] = 2

        self.targetDigests["1.3"] = (
            ["8a9ba2898e1d0d774eca6ba5b4627a11e5588ba85c8851336eb38de4683050a7"],
            CraftHash.HashAlgorithm.SHA256,
        )
        self.targetDigests["1.3.1"] = (
            ["38ef96b8dfe510d42707d9c781877914792541133e1870841463bfa73f883e32"],
            CraftHash.HashAlgorithm.SHA256,
        )
        self.targetDigests["1.3.2"] = (
            ["d7a0654783a4da529d1bb793b7ad9c3318020af77667bcae35f95d0e42a792f3"],
            CraftHash.HashAlgorithm.SHA256,
        )
        self.targetDigests["1.4"] = (
            ["4f11c512053d7bab8d9e9b89bde3575add3e4c50a383b42ef6cb837035fc5a7c"],
            CraftHash.HashAlgorithm.SHA256,
        )

        self.description = "The zlib compression and decompression library"
        self.webpage = "https://www.zlib.net"
        self.releaseManagerId = 5303
        self.defaultTarget = "1.4"

        if CraftCore.compiler.platform.isMobile:
            self.targets["sdk"] = ""
            self.defaultTarget = "sdk"

    def setDependencies(self):
        self.runtimeDependencies["virtual/base"] = None


class PackageCMake(CMakePackageBase):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.subinfo.options.configure.args += [
            f"-DINSTALL_PKGCONFIG_DIR={CraftCore.standardDirs.craftRoot() / 'lib/pkgconfig'}",
            f"-DZLIB_BUILD_SHARED={self.subinfo.options.buildStatic.inverted.asOnOff}",
        ]

    def postInstall(self):
        lib = self.imageDir() / "lib"
        if CraftCore.compiler.compiler.isMinGW:
            return utils.copyFile(lib / "libzlib1.dll.a", lib / "libz.dll.a", linkOnly=False)
        if CraftCore.compiler.platform.isWindows:
            return utils.copyFile(lib / "zlib1.lib", lib / "zlib.lib", linkOnly=False)
        return True


class PackageAutoTools(AutoToolsPackageBase):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.subinfo.options.configure.autoreconf = False
        self.subinfo.options.configure.noCacheFile = True
        if self.subinfo.options.dynamic.buildStatic:
            self.subinfo.options.configure.staticArgs = Arguments(["--static"])
        else:
            self.subinfo.options.configure.staticArgs = Arguments(["--shared"])
        self.supportsCCACHE = False
        self.platform = ""


class PackageSdk(BinaryPackageBase):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.subinfo.options.package.disableBinaryCache = True

    def fetch(self):
        return True

    def unpack(self):
        return True

    def sdkPrefix(self) -> Path:
        if CraftCore.compiler.platform.isAndroid:
            return Path(os.environ["ANDROID_NDK"]) / "toolchains/llvm/prebuilt" / os.environ.get("ANDROID_NDK_HOST", "linux-x86_64") / "sysroot/usr"
        return Path(CraftCore.cache.getCommandOutput("xcrun", f"--sdk {CraftCore.compiler.appleSdk} --show-sdk-path")[1].strip()) / "usr"

    def install(self):
        prefix = self.sdkPrefix()
        match = re.search(r'#define ZLIB_VERSION "([^"]+)"', (prefix / "include/zlib.h").read_text(encoding="UTF-8", errors="ignore"))
        if not match:
            CraftCore.log.error(f"Failed to find the zlib version in {prefix}")
            return False
        pkgConfigDir = self.installDir() / "lib/pkgconfig"
        if not utils.createDir(pkgConfigDir):
            return False
        return utils.configureFile(
            self.blueprintDir() / "zlib.pc.in",
            pkgConfigDir / "zlib.pc",
            {"prefix": prefix.as_posix(), "VERSION": match.group(1)},
            atOnly=True,
        )


if CraftCore.compiler.platform.isMobile:

    class Package(PackageSdk):
        pass

elif CraftCore.compiler.platform.isWindows or CraftCore.compiler.platform.isApple:

    class Package(PackageCMake):
        pass

else:

    class Package(PackageAutoTools):
        pass
