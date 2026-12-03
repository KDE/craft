import info
from Package.CMakePackageBase import CMakePackageBase
from Utils import CraftHash


class subinfo(info.infoclass):
    def setDependencies(self):
        self.runtimeDependencies["virtual/base"] = None

    def setTargets(self):
        self.description = "XML parser library written in C"
        self.releaseManagerId = 770

        for ver in ["2.1.0", "2.2.10", "2.7.3", "2.9.0", "2.11.0"]:
            self.targets[ver] = "https://github.com/libexpat/libexpat/releases/download/R_{tag}/expat-{ver}.tar.gz".format(tag=ver.replace(".", "_"), ver=ver)
            self.targetInstSrc[ver] = "expat-" + ver

        self.targetDigests["2.1.0"] = "b08197d146930a5543a7b99e871cba3da614f6f0"
        self.targetDigests["2.2.10"] = (["bf42d1f52371d23684de36cc6d2f0f1acd02de264d1105bdc17792bbeb7e7ceb"], CraftHash.HashAlgorithm.SHA256)
        self.targetDigests["2.7.3"] = (["821ac9710d2c073eaf13e1b1895a9c9aa66c1157a99635c639fbff65cdbdd732"], CraftHash.HashAlgorithm.SHA256)
        self.targetDigests["2.9.0"] = (["16afbb9cefead2aa278105cf27d9f597bde7fbf3dbb85015857ca7ca6a4e89ba"], CraftHash.HashAlgorithm.SHA256)
        self.targetDigests["2.11.0"] = (["b3e3fcbb629e4d357a9cc0af5b146b85959bcf1cefe87e529d2c0a9234be737f"], CraftHash.HashAlgorithm.SHA256)

        self.patchToApply["2.1.0"] = ("expat-2.1.0-20130311.diff", 1)
        self.patchToApply["2.2.10"] = [("expat-2.2.10-20210426.diff", 1), ("expat-2.1.0-20130311.diff", 1)]
        self.patchLevel["2.2.10"] = 5

        self.defaultTarget = "2.11.0"


class Package(CMakePackageBase):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        # both examples and tests can be run here
        self.subinfo.options.configure.args = [
            "-DEXPAT_BUILD_EXAMPLES=OFF",
            "-DEXPAT_BUILD_PKGCONFIG=ON",
            "-DEXPAT_BUILD_DOCS=OFF",
            "-DCMAKE_DEBUG_POSTFIX=",
        ]
        self.subinfo.options.configure.args += [
            f"-DEXPAT_BUILD_TOOLS={self.subinfo.options.dynamic.buildTools.asOnOff}",
            f"-DEXPAT_SHARED_LIBS={self.subinfo.options.dynamic.buildStatic.inverted.asOnOff}",
            f"-DEXPAT_BUILD_TESTS={self.subinfo.options.dynamic.buildTests.asOnOff}",
        ]  # available only from 2.1.0-beta3
