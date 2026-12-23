# SPDX-License-Identifier: BSD-2-Clause
# SPDX-FileCopyrightText: 2023 Hannah von Reth <vonreth@kde.org>

import sys
from pathlib import Path

import info
import utils
from CraftCore import CraftCore
from Package.AutoToolsPackageBase import AutoToolsPackageBase
from Package.MSBuildPackageBase import MSBuildPackageBase
from Utils import CraftHash
from Utils.Arguments import Arguments


class subinfo(info.infoclass):
    def registerOptions(self):
        self.parent.package.categoryInfo.platforms &= CraftCore.compiler.Platforms.Native
        if CraftCore.compiler.compiler.isMinGW:
            self.parent.package.categoryInfo.compiler = CraftCore.compiler.Compiler.NoCompiler

    def setTargets(self):
        self.description = "Python is a high-level, general-purpose programming language"
        self.webpage = "https://www.python.org"
        self.releaseManagerId = 13254

        for ver in ["3.11.7", "3.11.11", "3.12.13", "3.14.10"]:
            self.targets[ver] = f"https://www.python.org/ftp/python/{ver}/Python-{ver}.tar.xz"
            self.targetInstSrc[ver] = f"Python-{ver}"

        self.targetDigests["3.11.7"] = (["18e1aa7e66ff3a58423d59ed22815a6954e53342122c45df20c96877c062b9b7"], CraftHash.HashAlgorithm.SHA256)
        self.targetDigests["3.12.13"] = (["c08bc65a81971c1dd5783182826503369466c7e67374d1646519adf05207b684"], CraftHash.HashAlgorithm.SHA256)
        self.targetDigests["3.14.10"] = (["de414a57119abef52784d8993e341d53aed635fc2b05c2607d9f98a2c5b72032"], CraftHash.HashAlgorithm.SHA256)

        self.patchToApply["3.11.7"] = [("0018-fix-sysconfig-include.patch", 1)]
        self.patchToApply["3.11.11"] = [("0018-fix-sysconfig-include.patch", 1)]
        self.patchToApply["3.12.13"] = [("0018-fix-sysconfig-include.patch", 1)]
        self.patchToApply["3.14.10"] = [
            ("0018-fix-sysconfig-include-3.14.patch", 1),
            ("0019-openssl-4-3.14.patch", 1),
            ("6fea59a043a6467bfccc15f1c4c71c26aefd0a23.patch", 1),
            ("71a0b044789efe2583ff9b9e3d28528e9dd20f7f.patch", 1),
            ("7d9da9208fc3dc126bebca6844dfe312afc43c34.patch", 1),
            ("ac1d49f4fbb33941475c5aa3cb663ab39d64cb73.patch", 1),
            ("8aa5d657e4d3f1a4cca5ff6c976e2e868e0a9056.patch", 1),
            ("823087b4f5df6f6e6bf70bfd231fb5c5ecfc40b7.patch", 1),
        ]

        if CraftCore.compiler.compiler.isMSVC:
            self.patchToApply["3.11.7"] += [(".msvc/patches", 1)]
            self.patchToApply["3.11.11"] += [(".msvc/patches", 1)]
            self.patchToApply["3.12.13"] += [(".msvc/patches-3.12", 1)]
            self.patchToApply["3.14.10"] += [
                (f".msvc/patches-3.14/{p}", 1)
                for p in [
                    "0003-use-vcpkg-zlib.patch",
                    "0004-devendor-external-dependencies.patch",
                    "0005-dont-copy-vcruntime.patch",
                    "0021-use-system-libmpdec.patch",
                    "0022-use-system-zstd.patch",
                ]
            ]

        self.patchLevel["3.11.7"] = 3
        self.patchLevel["3.11.11"] = 1
        self.patchLevel["3.14.10"] = 2

        self.defaultTarget = "3.14.10"

    def setDependencies(self):
        self.buildDependencies["dev-utils/automake"] = None
        self.runtimeDependencies["libs/libb2"] = None
        self.runtimeDependencies["libs/libbzip2"] = None
        self.runtimeDependencies["libs/expat"] = None
        self.runtimeDependencies["libs/openssl"] = None
        self.runtimeDependencies["libs/gettext"] = None
        self.runtimeDependencies["libs/sqlite"] = None
        self.runtimeDependencies["libs/libffi"] = None
        self.runtimeDependencies["libs/liblzma"] = None
        self.runtimeDependencies["libs/mpdecimal"] = None
        self.runtimeDependencies["libs/libzstd"] = None
        self.runtimeDependencies["libs/zlib"] = None


if CraftCore.compiler.compiler.isMSVC:

    class Package(MSBuildPackageBase):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            # msvc support and patches are based on https://github.com/microsoft/vcpkg/tree/0e47c1985273129e4d0ee52ff73bed9125555de8/ports/python3
            self.subinfo.options.configure.projectFile = self.sourceDir() / "PCbuild/pcbuild.proj"
            self.subinfo.options.configure.args += [
                "/p:IncludeExtensions=true",
                "/p:IncludeExternals=true",
                "/p:IncludeCTypes=true",
                "/p:IncludeSSL=true",
                "/p:IncludeTkinter=false",
                "/p:IncludeTests=false",
                f"/p:ForceImportBeforeCppTargets={self.sourceDir()}/PCbuild/python_vcpkg.props",
            ]

        def configure(self, defines=""):
            vars = {"VCPKG_LIBRARY_LINKAGE": "dynamic", "CURRENT_INSTALLED_DIR": CraftCore.standardDirs.craftRoot(), "VCPKG_TARGET_ARCHITECTURE": "x64"}

            def addLib(key, libName, libNameDebug=None):
                if not libNameDebug:
                    libNameDebug = libName
                vars[f"{key}_RELEASE"] = CraftCore.standardDirs.craftRoot() / f"lib/{libName}.lib"
                vars[f"{key}_DEBUG"] = CraftCore.standardDirs.craftRoot() / f"lib/{libNameDebug}.lib"

            addLib("BZ2", "bz2", "bz2d")
            addLib("CRYPTO", "libcrypto")
            addLib("EXPAT", "libexpat", "libexpatd")
            addLib("FFI", "ffi")
            addLib("LZMA", "lzma")
            addLib("MPDECIMAL", "libmpdec")
            addLib("ZSTD", "zstd")
            addLib("SQLITE", "sqlite3")
            addLib("SSL", "libssl")
            addLib("ZLIB", "zlib1")
            if not utils.configureFile(self.blueprintDir() / ".msvc/python_vcpkg.props.in", self.sourceDir() / "PCbuild/python_vcpkg.props", vars):
                return False
            if not utils.configureFile(self.blueprintDir() / ".msvc/openssl.props.in", self.sourceDir() / "PCbuild/openssl.props", vars):
                return False

            with (self.sourceDir() / "PCbuild/libffi.props").open("wt", encoding="UTF-8") as out:
                out.write("<?xml version='1.0' encoding='utf-8'?><Project xmlns='http://schemas.microsoft.com/developer/msbuild/2003' />")

            return super().configure()

        def make(self):
            with utils.ScopedEnv({"PythonForBuild": sys.executable}):
                return super().make()

        def install(self):
            self.cleanImage()
            verMinor = self.subinfo.buildTarget.split(".")[1]
            debugSuffix = "_d" if self.buildType() == "Debug" else ""
            arch = "amd64" if CraftCore.compiler.architecture.isX86_64 else "arm64"
            for p in ["python", "pythonw", "venvlauncher", "venvwlauncher"]:
                if not utils.copyFile(self.sourceDir() / f"PCbuild/{arch}/{p}{debugSuffix}.exe", self.imageDir() / f"bin/{p}{debugSuffix}.exe"):
                    return False
                if self.buildType() == "Debug":
                    if not utils.createShim(
                        self.imageDir() / f"bin/{p}.exe", self.imageDir() / f"bin/{p}{debugSuffix}.exe", architecture=CraftCore.compiler.architecture
                    ):
                        return False
            if not self._globCopy(self.sourceDir() / f"PCbuild/{arch}", self.imageDir() / "bin", ["*.dll"]):
                return False
            for p in ["python3", f"python3{verMinor}"]:
                if not utils.copyFile(self.sourceDir() / f"PCbuild/{arch}/{p}{debugSuffix}.lib", self.imageDir() / f"lib/{p}.lib"):
                    return False
            if not self._globCopy(self.sourceDir() / f"PCbuild/{arch}", self.imageDir() / "bin/DLLs", ["*.pyd"]):
                return False
            if not utils.copyDir(self.sourceDir() / "Include/", self.imageDir() / f"include/python3.{verMinor}"):
                return False
            if not utils.copyFile(self.sourceDir() / "PC/pyconfig.h", self.imageDir() / f"include/python3.{verMinor}/pyconfig.h"):
                return False
            if not utils.copyDir(self.sourceDir() / "Lib", self.imageDir() / "bin/Lib"):
                return False

            # Install python3 too. This is a similar mechanism as "python-is-python3" on debian
            if not utils.createShim(
                self.imageDir() / "bin/python3.exe", self.imageDir() / f"bin/python{debugSuffix}.exe", architecture=CraftCore.compiler.architecture
            ):
                return False

            return True

else:

    class Package(AutoToolsPackageBase):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.shell.useMSVCCompatEnv = True
            # we call it specially in configure
            self.subinfo.options.configure.autoreconf = False
            self.subinfo.options.configure.args += [
                "--without-static-libpython",
                "--enable-ipv6",
                "--with-system-expat",
                "--with-system-libmpdec",
                "--with-pkg-config=yes",
                "--enable-loadable-sqlite-extensions",
                "--with-libc=",
                # if enabled it will somtimes install pip sometimes not,
                # if needed we can still call python3 -m ensurepip
                "--with-ensurepip=no",
            ]
            if CraftCore.compiler.platform.isLinux and CraftCore.compiler.isCrossCompiling:
                self.subinfo.options.configure.args += [
                    f"--with-build-python={CraftCore.standardDirs.craftHostRoot()}/bin/python3",
                    "ac_cv_file__dev_ptmx=yes",
                    "ac_cv_file__dev_ptc=no",
                ]
            if CraftCore.compiler.platform.isMacOS:
                self.subinfo.options.configure.noLibDir = True
                self.subinfo.options.configure.staticArgs = Arguments()
                self.subinfo.options.configure.args += [
                    f"--enable-framework={CraftCore.standardDirs.craftRoot()}/lib",
                    "--with-dbmliborder=ndbm",
                    "py_cv_module__gdbm=n/a",
                ]
                self.subinfo.options.install.args += [f"PYTHONAPPSDIR={CraftCore.standardDirs.craftRoot()}"]

        def install(self):
            self.subinfo.options.make.supportsMultijob = False
            if not super().install():
                return False
            minorVersion = self.buildTarget.split(".")[1]
            if CraftCore.compiler.platform.isMacOS:
                if not utils.system(
                    ["install_name_tool", "-id", f"@rpath/Python.framework/Versions/3.{minorVersion}/Python", self.imageDir() / "lib/Python.framework/Python"]
                ):
                    return False
                # python needs argv0 to be the location of the binary
                # this doesn't work with symlinks, therefor we use shims
                binDir = self.imageDir() / "bin"
                for x in binDir.iterdir():
                    if x.is_symlink():
                        # the link points to the installation prefix...
                        dest = Path(x.readlink()).relative_to(CraftCore.standardDirs.craftRoot())
                        x.unlink()
                        # now we are located in bin, but dest is relative to the root
                        if not utils.createShim(x, Path("..") / dest):
                            return False

                pkgconfigDir = self.imageDir() / "lib/Python.framework/Versions/Current/lib/pkgconfig/"
                pkgconfigDirDest = self.imageDir() / "lib/pkgconfig"
                pkgconfigDirDest.mkdir(exist_ok=True, parents=True)
                for x in pkgconfigDir.glob("*.pc"):
                    if not utils.createSymlink(x, pkgconfigDirDest / x.name):
                        return False

            # Install versionless python bin too. This is a similar mechanism as "python-is-python3" on debian
            if not utils.createShim(
                self.installDir() / f"bin/python{CraftCore.compiler.platform.executableSuffix}",
                self.installDir() / f"bin/python3{CraftCore.compiler.platform.executableSuffix}",
                architecture=CraftCore.compiler.architecture,
            ):
                return False

            if CraftCore.compiler.platform.isLinux:
                # create a versionless path that we can use eg. in CraftSetupHelper
                return utils.createSymlink(
                    self.installDir() / f"lib/python3.{minorVersion}/site-packages", self.installDir() / "lib/python/site-packages", targetIsDirectory=True
                )

            return True

        def unittest(self):
            # https://github.com/Homebrew/homebrew-core/blob/6cf9a08bcd4afc6633d45ec31aba27e7b3beda78/Formula/p/python@3.11.rb#L496
            for module in ["sqlite3", "_ctypes", "_decimal", "pyexpat", "readline", "zlib"]:
                if not utils.system([self.imageDir() / "bin/python3", "-c", f"import {module}"]):
                    return False
            return True
