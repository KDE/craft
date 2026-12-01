# SPDX-License-Identifier: BSD-2-Clause
# SPDX-FileCopyrightText: 2026 Hannah von Reth <vonreth@kde.org>

import info
import utils
from CraftCore import CraftCore
from Package.AutoToolsPackageBase import AutoToolsPackageBase
from Package.MakeFilePackageBase import MakeFilePackageBase
from Utils import CraftHash
from Utils.Arguments import Arguments


class subinfo(info.infoclass):
    def setTargets(self):
        self.description = "Correctly rounded arbitrary precision decimal floating point arithmetic (libmpdec)"
        self.webpage = "https://www.bytereef.org/mpdecimal/"
        self.releaseManagerId = 11578

        for ver in ["4.0.1"]:
            self.targets[ver] = f"https://www.bytereef.org/software/mpdecimal/releases/mpdecimal-{ver}.tar.gz"
            self.targetInstSrc[ver] = f"mpdecimal-{ver}"
        self.targetDigests["4.0.1"] = (["96d33abb4bb0070c7be0fed4246cd38416188325f820468214471938545b1ac8"], CraftHash.HashAlgorithm.SHA256)

        self.defaultTarget = "4.0.1"

    def setDependencies(self):
        self.runtimeDependencies["virtual/base"] = None


if CraftCore.compiler.compiler.isMSVC:

    class Package(MakeFilePackageBase):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.subinfo.options.useShadowBuild = False
            self.subinfo.options.make.supportsMultijob = False

        @property
        def _libName(self):
            return f"libmpdec-{self.buildTarget}"

        def make(self):
            libDir = self.sourceDir() / "libmpdec"
            if not utils.copyFile(libDir / "Makefile.vc", libDir / "Makefile"):
                return False
            machine = "x64" if CraftCore.compiler.architecture.isX86_64 else "ansi64"
            debug = "1" if self.buildType() == "Debug" else "0"
            return utils.system(
                Arguments([self.makeProgram, self.makeOptions([f"MACHINE={machine}", f"DEBUG={debug}", f"{self._libName}.dll"])]), cwd=libDir
            )

        def install(self):
            self.cleanImage()
            libDir = self.sourceDir() / "libmpdec"
            return (
                utils.copyFile(libDir / f"{self._libName}.dll", self.imageDir() / f"bin/{self._libName}.dll")
                and utils.copyFile(libDir / f"{self._libName}.dll.lib", self.imageDir() / "lib/libmpdec.lib")
                and utils.copyFile(libDir / "mpdecimal.h", self.imageDir() / "include/mpdecimal.h")
            )

else:

    class Package(AutoToolsPackageBase):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.subinfo.options.useShadowBuild = False
            self.subinfo.options.configure.autoreconf = False
            self.subinfo.options.configure.args += ["--disable-cxx", "--disable-doc"]
