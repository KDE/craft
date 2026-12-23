# SPDX-License-Identifier: BSD-2-Clause
# SPDX-FileCopyrightText: 2018 Łukasz Wojniłowicz <lukasz.wojnilowicz@gmail.com>

import info
from CraftCore import CraftCore
from Package.AutoToolsPackageBase import AutoToolsPackageBase
from Utils import CraftHash


class subinfo(info.infoclass):
    def registerOptions(self):
        if CraftCore.compiler.compiler.isMSVC and CraftCore.compiler.architecture.isArm64:
            self.options.dynamic.setDefault("buildTests", False)

    def setTargets(self):
        self.webpage = "https://www.gnu.org/software/libunistring/"
        self.releaseManagerId = 1747

        for ver in ["0.9.10", "1.2", "1.3", "1.4.1", "1.4.2", "1.5"]:
            self.targets[ver] = f"https://ftpmirror.gnu.org/gnu/libunistring/libunistring-{ver}.tar.xz"
            self.archiveNames[ver] = f"libunistring-{ver}.tar.xz"
            self.targetInstSrc[ver] = f"libunistring-{ver}"
        self.targetDigests["0.9.10"] = (["eb8fb2c3e4b6e2d336608377050892b54c3c983b646c561836550863003c05d7"], CraftHash.HashAlgorithm.SHA256)
        self.targetDigests["1.2"] = (["632bd65ed74a881ca8a0309a1001c428bd1cbd5cd7ddbf8cedcd2e65f4dcdc44"], CraftHash.HashAlgorithm.SHA256)
        self.targetDigests["1.3"] = (["f245786c831d25150f3dfb4317cda1acc5e3f79a5da4ad073ddca58886569527"], CraftHash.HashAlgorithm.SHA256)
        self.targetDigests["1.4.1"] = (["67d88430892527861903788868c77802a217b0959990f7449f2976126a307763"], CraftHash.HashAlgorithm.SHA256)
        self.targetDigests["1.4.2"] = (["5b46e74377ed7409c5b75e7a96f95377b095623b689d8522620927964a41499c"], CraftHash.HashAlgorithm.SHA256)
        self.targetDigests["1.5"] = (["fe89007a8a414ae4790b816b86859e877d3ab135db3c37f06541ff7e85ac344b"], CraftHash.HashAlgorithm.SHA256)
        self.patchToApply["1.5"] = [("libunistring-1.5-disable-tests.diff", 1)]
        self.patchLevel["1.5"] = 1

        self.defaultTarget = "1.5"

    def setDependencies(self):
        self.buildDependencies["dev-utils/automake"] = None
        self.runtimeDependencies["libs/iconv"] = None


class Package(AutoToolsPackageBase):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.shell.useMSVCCompatEnv = True
        if not self.buildTests:
            self.subinfo.options.configure.args += ["--disable-tests"]
        if CraftCore.compiler.platform.isWindows:
            self.subinfo.options.configure.args += ["--disable-namespacing"]

    def unpack(self):
        if not super().unpack():
            return False
        if CraftCore.compiler.compiler.isMSVC and CraftCore.compiler.architecture.isArm64:
            # cvtres assumes x64 if no machine type is specified
            for name in ["Makefile.am", "Makefile.in"]:
                makefile = self.sourceDir() / "lib" / name
                content = makefile.read_text(encoding="utf-8")
                makefile.write_text(content.replace("cvtres -out:", "cvtres -machine:ARM64 -out:"), encoding="utf-8", newline="\n")
        return True
