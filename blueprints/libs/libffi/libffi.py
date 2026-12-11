import info
from CraftCore import CraftCore
from Package.AutoToolsPackageBase import AutoToolsPackageBase
from Utils import CraftHash


class subinfo(info.infoclass):
    def setTargets(self):
        self.webpage = "https://github.com/libffi/libffi/"
        self.description = "A portable foreign-function interface library."
        self.releaseManagerId = 1611

        for ver in ["3.3", "3.4.6", "3.4.7", "3.5.2", "3.8.2", "3.8.3"]:
            self.targets[ver] = f"https://github.com/libffi/libffi/releases/download/v{ver}/libffi-{ver}.tar.gz"
            self.targetInstSrc[ver] = f"libffi-{ver}"
        self.targetDigests["3.3"] = (["72fba7922703ddfa7a028d513ac15a85c8d54c8d67f55fa5a4802885dc652056"], CraftHash.HashAlgorithm.SHA256)
        self.targetDigests["3.4.6"] = (["b0dea9df23c863a7a50e825440f3ebffabd65df1497108e5d437747843895a4e"], CraftHash.HashAlgorithm.SHA256)
        self.targetDigests["3.5.2"] = (["f3a3082a23b37c293a4fcd1053147b371f2ff91fa7ea1b2a52e335676bac82dc"], CraftHash.HashAlgorithm.SHA256)
        self.targetDigests["3.8.2"] = (["a699fda2b090c4b46cb79cf60c4dacfce480eb05742c0de66acf3af174a47f92"], CraftHash.HashAlgorithm.SHA256)
        self.targetDigests["3.8.3"] = (["ec4eced49619165c5a18a66b00a0a501250e74eb1b0e7b6547c8beabf95a98e2"], CraftHash.HashAlgorithm.SHA256)
        self.patchToApply["3.3"] = [("libffi-3.3-20210126.diff", 1)]
        self.patchLevel["3.3"] = 2

        self.defaultTarget = "3.8.3"

    def setDependencies(self):
        self.buildDependencies["virtual/base"] = None


class Package(AutoToolsPackageBase):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.shell.useMSVCCompatEnv = True
        if CraftCore.compiler.compiler.isMSVC:
            wrapper = self.shell.toNativePath(self.sourceDir() / "msvcc.sh")
            arch = ""
            if CraftCore.compiler.architecture.isX86_64:
                arch = " -m64"
            elif CraftCore.compiler.architecture.isArm64:
                arch = " -marm64"
            self.subinfo.options.configure.args += [f"CCAS={wrapper}{arch}"]
            self.subinfo.options.configure.cflags += " -DFFI_BUILDING_DLL"
        self.subinfo.options.configure.args += [
            "--enable-portable-binary",
            "--disable-docs",
            "--disable-multi-os-directory",
        ]
