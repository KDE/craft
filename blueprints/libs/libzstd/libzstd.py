import info
from CraftCore import CraftCore
from Package.CMakePackageBase import CMakePackageBase


class subinfo(info.infoclass):
    def setTargets(self):
        self.svnTargets["master"] = "https://github.com/facebook/zstd.git"
        for ver in ["1.5.5", "1.5.6", "1.5.7", "1.6.0"]:
            self.targets[ver] = f"https://github.com/facebook/zstd/releases/download/v{ver}/zstd-{ver}.tar.gz"
            self.targetInstSrc[ver] = f"zstd-{ver}"
            self.targetConfigurePath[ver] = "build/cmake"
            self.targetDigestUrls[ver] = [f"https://github.com/facebook/zstd/releases/download/v{ver}/zstd-{ver}.tar.gz.sha256"]
        if CraftCore.compiler.compiler.isMSVC:
            self.patchToApply["1.5.6"] = [("3999.patch", 1)]
        self.description = "Fast real-time compression algorithm "
        self.defaultTarget = "1.6.0"

    def setDependencies(self):
        self.runtimeDependencies["virtual/base"] = None


class Package(CMakePackageBase):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.subinfo.options.configure.args += [
            "-DZSTD_LEGACY_SUPPORT=ON",
            "-DZSTD_MULTITHREAD_SUPPORT=ON",
            f"-DZSTD_BUILD_TESTS={(self.subinfo.options.dynamic.buildTests and self.subinfo.options.dynamic.buildStatic).asOnOff}",
            "-DZSTD_BUILD_CONTRIB=OFF",
            f"-DZSTD_BUILD_PROGRAMS={self.subinfo.options.dynamic.buildTools.asOnOff}",
            f"-DZSTD_PROGRAMS_LINK_SHARED={self.subinfo.options.dynamic.buildStatic.inverted.asOnOff}",
            f"-DZSTD_BUILD_STATIC={self.subinfo.options.dynamic.buildStatic.asOnOff}",
            f"-DZSTD_BUILD_SHARED={self.subinfo.options.dynamic.buildStatic.inverted.asOnOff}",
        ]
