# -*- coding: utf-8 -*-
# Copyright Hannah von Reth <vonreth@kde.org>
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions
# are met:
# 1. Redistributions of source code must retain the above copyright
#    notice, this list of conditions and the following disclaimer.
# 2. Redistributions in binary form must reproduce the above copyright
#    notice, this list of conditions and the following disclaimer in the
#    documentation and/or other materials provided with the distribution.
#
# THIS SOFTWARE IS PROVIDED BY THE REGENTS AND CONTRIBUTORS ``AS IS'' AND
# ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
# ARE DISCLAIMED.  IN NO EVENT SHALL THE REGENTS OR CONTRIBUTORS BE LIABLE
# FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
# DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS
# OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION)
# HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT
# LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY
# OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF
# SUCH DAMAGE.

import argparse
import collections
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Optional

from CraftCore import CraftCore
from CraftOS.osutils import OsUtils
from Utils.CaseInsensitiveDict import CaseInsensitiveDict

# The minimum python version for craft please edit here
# if you add code that changes this requirement
MIN_PY_VERSION = (3, 11, 0)


def log(msg, critical=False):
    CraftCore.debug.print(msg, sys.stderr)
    if critical:
        exit(1)


if sys.version_info[0:3] < MIN_PY_VERSION:
    log(
        "Error: Python too old!\n" "Craft needs at least Python Version %s.%s.%s\n" "Please install it and adapt your CraftSettings.ini" % MIN_PY_VERSION,
        critical=True,
    )

if not platform.machine().endswith("64"):
    log(
        f"Craft requires a 64bit operating system. Your are using: {platform.machine()}",
        critical=True,
    )


class SetupHelper(object):
    NeedsSetup = "KDEROOT" not in os.environ
    ForceReSetup = "CRAFT_FORCE_RESET" in os.environ
    _EnvironmentPopulated = False

    def __init__(self, args=None):
        self.args = args

        if CraftCore.settings.ciMode:
            CraftCore.settings.set("General", "AllowAnsiColor", "False")

        pristineEnvFile = CraftCore.standardDirs.etcDir() / "PristineCraftenv.json"

        if SetupHelper.ForceReSetup and pristineEnvFile.exists():
            with pristineEnvFile.open("rt", encoding="utf-8") as input:
                os.environ.clear()
                os.environ.update(json.loads(input.read()))
                SetupHelper.NeedsSetup = True
        elif SetupHelper.NeedsSetup:
            pristineEnvFile.parent.mkdir(parents=True, exist_ok=True)
            with pristineEnvFile.open("wt", encoding="utf-8") as out:
                env = CaseInsensitiveDict(os.environ)
                if "CRAFTROOT" in env:
                    del env["CRAFTROOT"]
                json.dump(dict(env), out, indent=4, sort_keys=True)

        if SetupHelper.NeedsSetup:
            SetupHelper.NeedsSetup = False
            SetupHelper._EnvironmentPopulated = True
            self.checkForEvilApplication()
            self.setupEnvironment()

    @staticmethod
    def _getOutput(command, shell=False, mergeStderr=True):
        CraftCore.log.debug(f"SetupHelper._getOutput: {command}")
        p = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if mergeStderr else subprocess.PIPE,
            shell=shell,
            universal_newlines=True,
            errors="backslashreplace",
        )
        out = p.stdout.strip()
        if not mergeStderr and p.stderr:
            # keep stderr out of output that gets parsed, e.g. the json printed by dumpenv.py
            CraftCore.log.debug(f"SetupHelper._getOutput: stderr {p.stderr.strip()}")
            if p.returncode != 0:
                out = f"{out}\n{p.stderr.strip()}".strip()
        CraftCore.log.debug(f"SetupHelper._getOutput: return {p.returncode} {out}")
        return p.returncode, out

    def run(self):
        parser = argparse.ArgumentParser()
        parser.add_argument("--get", action="store_true")
        parser.add_argument("--print-banner", action="store_true")
        parser.add_argument("--getenv", action="store_true")
        parser.add_argument("--setup", action="store_true")
        parser.add_argument("--format", action="store", choices=["json", "text", "null"], default="text")
        parser.add_argument("rest", nargs=argparse.REMAINDER)
        args = parser.parse_args()

        if args.get:
            default = ""
            if len(args.rest) == 3:
                default = args.rest[2]
            CraftCore.log.info(CraftCore.settings.get(args.rest[0], args.rest[1], default))
        elif args.print_banner:
            self.printBanner()
        elif args.getenv:
            self.printEnv(args.format)
        elif args.setup:
            self.printEnv(args.format)
            self.printBanner()

    def checkForEvilApplication(self):
        blackList = []
        if OsUtils.isWin():
            blackList += ["sh", "gcc", "g++", "cpp"]
        for app in blackList:
            location = shutil.which(app)
            if location:
                location = os.path.dirname(location)
                if not CraftCore.settings.ciMode:
                    log(
                        f'Found "{app}" in your PATH: "{location}"\n'
                        f"This application is known to cause problems with your configuration of Craft.\n"
                        f"Please remove it from PATH or manually set a value for PATH in your CraftSettings.ini:\n"
                        f"\n"
                        f"[Environment]\n"
                        f"PATH="
                        f"\n"
                    )
                else:
                    path = collections.OrderedDict.fromkeys(os.environ["Path"].split(os.path.pathsep))
                    del path[location]
                    self.addEnvVar("Path", os.path.pathsep.join(path))

    @staticmethod
    def printBanner():
        def printRow(name, value):
            log(f"{name:20}: {value}")

        printRow("Craft", CraftCore.standardDirs.craftRoot())
        printRow("ABI", CraftCore.compiler)
        printRow("Download directory", CraftCore.standardDirs.downloadDir())
        printRow("Cache repository", ", ".join(CraftCore.settings.cacheRepositoryUrls()))
        if not CraftCore.compiler.platform.isAndroid and CraftCore.settings.ciMode:
            printRow("EnvironmentUpdated", SetupHelper._EnvironmentPopulated)
            for key in ["CC", "CXX"]:
                printRow(key, f"{os.environ[key]!r} => {CraftCore.cache.findApplication(os.environ[key])}")

    def addEnvVar(self, key, val):
        os.environ[key] = str(val)

    def removeEnvVar(self, key):
        if key in os.environ:
            del os.environ[key]

    def addDefaultEnvVar(self, key, val):
        """call addEnvVar if key does not exist or is empty"""
        if key not in os.environ or not os.environ[key]:
            self.addEnvVar(key, val)

    def prependEnvVar(self, key: str, var: str, sep: str = os.path.pathsep) -> None:
        varList = []
        if not isinstance(var, list):
            varList = [var]
        else:
            varList = var
        if key in os.environ:
            env = varList + os.environ[key].split(sep)
            varList = list(collections.OrderedDict.fromkeys(env))
        val = sep.join([str(x) for x in varList])
        CraftCore.log.debug(f"Setting {key}={val}")
        os.environ[key] = val

    @staticmethod
    def _callVCVER(version: int, args: Optional[list] = None, prerelease: bool = False, latest: bool = True) -> str:
        if not args:
            args = []
        vswhere = os.path.join(CraftCore.standardDirs.craftBin(), "3rdparty", "vswhere", "vswhere.exe")
        command = [vswhere, "-property", "installationPath", "-nologo", "-products", "*"]
        if latest:
            command += ["-latest"]
        if prerelease:
            command += ["-prerelease"]
        if version:
            command += ["-version", f"[{version},{version+1})"]
        return SetupHelper._getOutput(command + args)[1]

    @staticmethod
    def _vcvarsArchitecture(architecture) -> str:
        host = CraftCore.compiler.hostArchitecture.vcvarsArchitecture
        target = architecture.vcvarsArchitecture
        return host if host == target else f"{host}_{target}"

    @staticmethod
    def getMSVCEnv(
        version: int = 0,
        architecture=None,
        toolset=None,
    ) -> str:
        args = SetupHelper._vcvarsArchitecture(architecture or CraftCore.compiler.hostArchitecture)
        path = ""
        # we prefer newer compiler that provide legacy toolchains
        if version:
            # the component ids of legacy toolsets differ between VS versions, so look for the toolset itself
            # the file contains the full toolset version, e.g. 14.44.35207
            toolsetFile = f"Microsoft.VCToolsVersion.v{CraftCore.compiler.getMsvcPlatformToolset()}.default.txt"
            for v in [18, 17, 16]:
                for candidate in SetupHelper._callVCVER(v, latest=False).splitlines():
                    versionFile = Path(candidate) / "VC/Auxiliary/Build" / toolsetFile
                    if versionFile.is_file():
                        path = candidate
                        if not toolset:
                            toolset = versionFile.read_text().strip()
                        break
                if path:
                    break

        if toolset:
            args += f" -vcvars_ver={toolset}"

        if not path:
            path = SetupHelper._callVCVER(version)
            if not path:
                path = SetupHelper._callVCVER(version, prerelease=True)
                if path:
                    log("Found MSVS only in a prerelease version. I will use that.")
        if not path:
            log(
                "Unable to locate Visual Studio.  Please install it with the C++ component. Aborting.",
                critical=True,
            )

        path = os.path.join(path, "VC")
        if not os.path.exists(os.path.join(path, "vcvarsall.bat")):
            path = os.path.join(path, "Auxiliary", "Build")
        path = os.path.join(path, "vcvarsall.bat")
        if not os.path.isfile(path):
            log(
                f"Failed to setup msvc compiler.\n{path} does not exist.",
                critical=True,
            )
        status, result = SetupHelper._getOutput(
            f'"{path}" {args} > NUL && "{sys.executable}" "{Path(__file__).parent}/dumpenv.py"', shell=True, mergeStderr=False
        )
        if status != 0:
            log(f"Failed to setup msvc compiler.\nExitcode: {result} ", critical=True)
        return CaseInsensitiveDict(json.loads(result))

    def getEnv(self):
        if CraftCore.compiler.compiler.isMSVC:
            return SetupHelper.getMSVCEnv(
                CraftCore.compiler.getInternalVersion(),
                CraftCore.compiler.architecture,
                CraftCore.compiler.msvcToolset,
            )
        return os.environ

    def setXDG(self):
        if OsUtils.isWin():
            self.prependEnvVar(
                "XDG_DATA_DIRS",
                [os.path.join(CraftCore.standardDirs.craftRoot(), "bin/data")],
            )
        else:
            self.prependEnvVar(
                "XDG_DATA_DIRS",
                [os.path.join(CraftCore.standardDirs.craftRoot(), "share")],
            )
            user = os.getenv("USER", self._getOutput(["id", "-u", "-n"])[1])
            self.prependEnvVar(
                "XDG_CONFIG_DIRS",
                [os.path.join(CraftCore.standardDirs.craftRoot(), "etc", "xdg")],
            )
            self.addEnvVar(
                "XDG_DATA_HOME",
                os.path.join(CraftCore.standardDirs.craftRoot(), "home", user, ".local5", "share"),
            )
            self.addEnvVar(
                "XDG_CONFIG_HOME",
                os.path.join(CraftCore.standardDirs.craftRoot(), "home", user, ".config"),
            )
            self.addEnvVar(
                "XDG_CACHE_HOME",
                os.path.join(CraftCore.standardDirs.craftRoot(), "home", user, ".cache"),
            )

    def _setupUnix(self):
        craftLibDir = CraftCore.standardDirs.craftRoot() / "lib"

        if CraftCore.compiler.platform.isFreeBSD:
            self.prependEnvVar("LD_LIBRARY_PATH", [craftLibDir])
            self.prependEnvVar("LDFLAGS", ["-Wl,-rpath,'$ORIGIN/../lib'", f"-L{craftLibDir}"], sep=" ")
        elif CraftCore.compiler.platform.isLinux:
            # we will later replace the hard coded path in BuildSystemBase.internalPostInstall
            self.prependEnvVar("LDFLAGS", [f"-Wl,-rpath,{craftLibDir}", f"-L{craftLibDir}"], sep=" ")
        self.prependEnvVar(
            "BISON_PKGDATADIR",
            os.path.join(CraftCore.standardDirs.craftRoot(), "share", "bison"),
        )
        self.addEnvVar("M4", CraftCore.standardDirs.craftHostRoot() / "bin/m4")

        # use the system fonts, keep the logic in sync with AppImagePackager
        fontConfigPath = Path("/etc/fonts")
        self.addEnvVar("FONTCONFIG_PATH", fontConfigPath if fontConfigPath.exists() else CraftCore.standardDirs.craftRoot() / "etc/fonts")

    def _writeAppleSdkPkgConfig(self) -> Path:
        pcDir = CraftCore.standardDirs.craftRoot() / "etc/sdk-pkgconfig"
        pcDir.mkdir(parents=True, exist_ok=True)
        sdkPath = Path(CraftCore.cache.getCommandOutput("xcrun", f"--sdk {CraftCore.compiler.appleSdk} --show-sdk-path")[1].strip())
        version = "1.2.12"
        zlibHeader = sdkPath / "usr/include/zlib.h"
        if zlibHeader.exists():
            match = re.search(r'#define ZLIB_VERSION "([^"]+)"', zlibHeader.read_text(errors="ignore"))
            if match:
                version = match.group(1)
        content = f"prefix={sdkPath}/usr\nincludedir=${{prefix}}/include\n\nName: zlib\nDescription: zlib compression library\nVersion: {version}\nLibs: -lz\nCflags:\n"
        pcFile = pcDir / "zlib.pc"
        if not pcFile.exists() or pcFile.read_text() != content:
            pcFile.write_text(content)
        return pcDir

    def _setupMac(self):
        # self.prependEnvVar("DYLD_LIBRARY_PATH", os.path.join(CraftCore.standardDirs.craftRoot(), "lib"))
        # we will later replace the hard coded path in BuildSystemBase.internalPostInstall
        # `-headerpad_max_install_names` ensures that the rpath can be set to paths of any length
        self.prependEnvVar(
            "LDFLAGS",
            [f"-Wl,-rpath,{CraftCore.standardDirs.craftRoot() / 'lib'}", f"-L{CraftCore.standardDirs.craftRoot() / 'lib'}", "-Wl,-headerpad_max_install_names"],
            sep=" ",
        )
        if CraftCore.compiler.platform.isNative:
            if CraftCore.compiler.macOSDeploymentTarget < 12:
                # https://developer.apple.com/documentation/xcode-release-notes/xcode-15-release-notes
                # Binaries using symbols with a weak definition crash at runtime on iOS 14/macOS 12 or older. This impacts primarily C++ projects due to their extensive use of weak symbols. (114813650) (FB13097713)
                # Workaround: Bump the minimum deployment target to iOS 15, macOS 12, watchOS 8 or tvOS 15, or add -Wl,-ld_classic to the OTHER_LDFLAGS build setting.
                try:
                    # does ld support -ld_classic
                    subprocess.check_call(
                        """echo "int main() {}" | /usr/bin/clang "-Wl,-ld_classic" -x c++ - -o /dev/null""", shell=True, stderr=subprocess.DEVNULL
                    )
                    self.var = self.prependEnvVar(
                        "LDFLAGS",
                        ["-Wl,-ld_classic"],
                        sep=" ",
                    )
                except:
                    pass
            self.addEnvVar(
                "MACOSX_DEPLOYMENT_TARGET",
                str(CraftCore.compiler.macOSDeploymentTarget),
            )
        self.prependEnvVar(
            "BISON_PKGDATADIR",
            os.path.join(CraftCore.standardDirs.craftRoot(), "share", "bison"),
        )
        self.addEnvVar("M4", CraftCore.standardDirs.craftHostRoot() / "bin/m4")
        try:
            dbusInstalled = bool(CraftCore.installdb.isInstalled("libs/dbus"))
        except sqlite3.OperationalError:
            # db might be locked
            dbusInstalled = False

        if dbusInstalled:
            serviceAgent = os.path.join(
                CraftCore.standardDirs.craftRoot(),
                "Library",
                "LaunchAgents",
                "org.freedesktop.dbus-session.plist",
            )
            if os.path.exists(serviceAgent):
                SetupHelper._getOutput(["launchctl", "load", "-Fw", serviceAgent])

    def _setupWin(self):
        self.addEnvVar("PYTHONUTF8", "1")
        if "HOME" not in os.environ:
            self.addEnvVar("HOME", os.getenv("USERPROFILE"))

        self.addEnvVar(
            "QTWEBENGINE_RESOURCES_PATH",
            os.path.join(CraftCore.standardDirs.craftRoot(), "bin"),
        )

        if CraftCore.compiler.compiler.isMinGW:
            self.prependEnvVar(
                "PATH",
                os.path.join(CraftCore.standardDirs.craftRoot(), "mingw64", "bin"),
            )

    def _setupAndroid(self):
        self.addEnvVar("ANDROID_ARCH", CraftCore.compiler.architecture.androidArchitecture)
        self.addEnvVar("ANDROID_ARCH_ABI", CraftCore.compiler.architecture.androidAbi)

    def setupEnvironment(self):
        originaleEnv = CaseInsensitiveDict(os.environ)

        # don't propagate a possibly set mkspec from the outside
        self.removeEnvVar("QMAKESPEC")

        sourceCommand = CraftCore.settings.get("Environment", "SourceCommand", False)
        if sourceCommand:
            status, result = SetupHelper._getOutput(
                f'{sourceCommand} && "{sys.executable}" "{Path(__file__).parent}/dumpenv.py"', shell=True, mergeStderr=False
            )
            if status != 0:
                log(f'Failed to setup "SourceCommand" {sourceCommand!r}. exit code: {result} ', critical=True)
                return
            os.environ.update(json.loads(result))

        for var, value in CraftCore.settings.getSection("Environment"):  # set and override existing values
            # the ini is case insensitive so sections are lowercase....
            if var.upper() == "SOURCECOMMAND":
                continue
            self.addEnvVar(var.upper(), value)
        os.environ.update(self.getEnv())

        self.addEnvVar("KDEROOT", CraftCore.standardDirs.craftRoot())
        # only set if not already explicitly set
        self.addDefaultEnvVar("SSL_CERT_FILE", CraftCore.standardDirs.etcDir() / "cacert.pem")
        self.addDefaultEnvVar("REQUESTS_CA_BUNDLE", CraftCore.standardDirs.etcDir() / "cacert.pem")

        if CraftCore.settings.getboolean("Compile", "UseCCache", False):
            self.addDefaultEnvVar(
                "CCACHE_DIR",
                CraftCore.settings.get(
                    "Paths",
                    "CCACHE_DIR",
                    os.path.join(CraftCore.standardDirs.craftRoot(), "build", "CCACHE"),
                ),
            )

        if CraftCore.compiler.platform.isWindows:
            self._setupWin()
        elif CraftCore.compiler.platform & (CraftCore.compiler.Platforms.MacOS | CraftCore.compiler.Platforms.iOS):
            self._setupMac()
        elif CraftCore.compiler.platform.isAndroid:
            self._setupAndroid()
        else:
            self._setupUnix()

        if CraftCore.compiler.isCrossCompiling:
            targetPkgConfigDirs = [str(CraftCore.standardDirs.craftRoot() / "lib/pkgconfig"), str(CraftCore.standardDirs.craftRoot() / "share/pkgconfig")]
            if CraftCore.compiler.platform.isIOS:
                targetPkgConfigDirs.append(str(self._writeAppleSdkPkgConfig()))
            targetPkgConfigDirs = os.path.pathsep.join(targetPkgConfigDirs)
            self.addEnvVar("PKG_CONFIG_LIBDIR", targetPkgConfigDirs)
            self.addEnvVar("PKG_CONFIG_PATH", targetPkgConfigDirs)
        else:
            PKG_CONFIG_PATH = collections.OrderedDict.fromkeys([os.path.join(CraftCore.standardDirs.craftRoot(), "lib", "pkgconfig")])
            if "PKG_CONFIG_PATH" in originaleEnv:
                PKG_CONFIG_PATH.update(collections.OrderedDict.fromkeys(originaleEnv["PKG_CONFIG_PATH"].split(os.path.pathsep)))
            else:
                pkgCOnfig = shutil.which("pkg-config", path=originaleEnv["PATH"])
                if pkgCOnfig:
                    out = self._getOutput("pkg-config --variable pc_path pkg-config", shell=True)
                    if out[0] == 0:
                        PKG_CONFIG_PATH.update(collections.OrderedDict.fromkeys(out[1].split(os.path.pathsep)))
            # remove homebrew paths on macOS, and covert the dict to a list
            PKG_CONFIG_PATH = [
                key for key in PKG_CONFIG_PATH if not (CraftCore.compiler.hostPlatform.isMacOS and key.startswith(("/opt/homebrew", "/usr/local")))
            ]
            self.prependEnvVar("PKG_CONFIG_PATH", os.path.pathsep.join(PKG_CONFIG_PATH))

        self.prependEnvVar("ACLOCAL_PATH", CraftCore.standardDirs.craftRoot() / "share/aclocal")

        self.prependEnvVar(
            "QT_PLUGIN_PATH",
            [
                CraftCore.standardDirs.craftRoot() / "plugins",
                CraftCore.standardDirs.craftRoot() / "lib/plugins",
                CraftCore.standardDirs.craftRoot() / "lib64/plugins",
                CraftCore.standardDirs.craftRoot() / "lib/x86_64-linux-gnu/plugins",
                CraftCore.standardDirs.craftRoot() / "lib/plugin",
            ],
        )

        self.prependEnvVar(
            "QML2_IMPORT_PATH",
            [
                CraftCore.standardDirs.craftRoot() / "qml",
                CraftCore.standardDirs.craftRoot() / "lib/qml",
                CraftCore.standardDirs.craftRoot() / "lib64/qml",
                CraftCore.standardDirs.craftRoot() / "lib/x86_64-linux-gnu/qml",
            ],
        )
        self.prependEnvVar("QML_IMPORT_PATH", os.environ["QML2_IMPORT_PATH"])
        self.prependEnvVar("QT_DATA_DIRS", CraftCore.standardDirs.locations.data)
        # force unit tests to not crop the log
        self.addEnvVar("QTEST_MAX_WARNINGS", 0)

        if CraftCore.settings.getboolean("General", "UseSandboxConfig", True):
            self.setXDG()

        self.prependEnvVar("PATH", CraftCore.standardDirs.craftBin())

        # prepend our venv python
        self.prependEnvVar(
            "PATH",
            [
                os.path.join(
                    CraftCore.standardDirs.etcDir(),
                    "virtualenv",
                    "3",
                    "Scripts" if CraftCore.compiler.platform.isWindows else "bin",
                ),
            ],
        )

        # make sure that craftroot bin is the first to look for dlls etc
        self.prependEnvVar(
            "PATH",
            [
                CraftCore.standardDirs.craftHostRoot() / "dev-utils/bin",
                CraftCore.standardDirs.craftHostRoot() / "bin",
                CraftCore.standardDirs.craftHostRoot() / "libexec",
            ],
        )
        if CraftCore.compiler.hostPlatform.isWindows:
            self.prependEnvVar(
                "PATH",
                CraftCore.standardDirs.craftHostRoot() / "bin/Scripts",
            )

        if CraftCore.compiler.compiler.isClang:
            if CraftCore.compiler.platform.isAndroid:
                if CraftCore.compiler.architecture.isArm64:
                    compiler = "aarch64-linux-android"
                elif CraftCore.compiler.architecture.isArm32:
                    compiler = "armv7a-linux-androideabi"
                elif CraftCore.compiler.architecture.isX86_32:
                    compiler = "i686-linux-android"
                else:
                    compiler = f"{CraftCore.compiler.architecture.androidArchitecture}-linux-android"
                ndk_path = os.path.join(os.environ["ANDROID_NDK"], "toolchains/llvm/prebuilt", os.environ.get("ANDROID_NDK_HOST", "linux-x86_64"), "bin")

                self.addEnvVar("CC", f"{ndk_path}/{compiler}{CraftCore.compiler.androidApiLevel()}-clang")
                self.addEnvVar("CXX", f"{ndk_path}/{compiler}{CraftCore.compiler.androidApiLevel()}-clang++")
            elif OsUtils.isUnix() and CraftCore.settings.getboolean("General", "UseSystemClang", True):
                self.addEnvVar("CC", "/usr/bin/clang")
                self.addEnvVar("CXX", "/usr/bin/clang++")
            else:
                if CraftCore.compiler.compiler.isMSVC:
                    self.addDefaultEnvVar("CC", "clang-cl")
                    self.addDefaultEnvVar("CXX", "clang-cl")
                else:
                    self.addDefaultEnvVar("CC", "clang")
                    self.addDefaultEnvVar("CXX", "clang")
        elif CraftCore.compiler.compiler.isGCC:
            if not CraftCore.compiler.isHostArchitecture and CraftCore.compiler.architecture == CraftCore.compiler.Architecture.x86_32:
                self.addEnvVar("CC", "gcc -m32")
                self.addEnvVar("CXX", "g++ -m32")
                self.addEnvVar("AS", "gcc -c -m32")
            else:
                self.addDefaultEnvVar("CC", "gcc")
                self.addDefaultEnvVar("CXX", "g++")
        elif CraftCore.compiler.compiler.isMSVC:
            self.addDefaultEnvVar("CC", "cl")
            self.addDefaultEnvVar("CXX", "cl")

        if CraftCore.settings.getboolean(
            "General",
            "AllowAnsiColor",
            not CraftCore.settings.ciMode,
        ):
            # different non standard env switches
            self.addEnvVar("CLICOLOR_FORCE", "1")
            self.addEnvVar("CLICOLOR", "1")
            self.addEnvVar("ANSICON", "1")
            if CraftCore.compiler.compiler.isClang and CraftCore.compiler.compiler.isMSVC:
                self.prependEnvVar("CFLAGS", "-fcolor-diagnostics -fansi-escape-codes", sep=" ")
                self.prependEnvVar("CXXFLAGS", "-fcolor-diagnostics -fansi-escape-codes", sep=" ")
            elif CraftCore.compiler.compiler.isGCCLike:
                self.prependEnvVar("CFLAGS", "-fdiagnostics-color=always", sep=" ")
                self.prependEnvVar("CXXFLAGS", "-fdiagnostics-color=always", sep=" ")

            if OsUtils.isWin():
                self.addEnvVar("TERM", "xterm-256color")  # pretend to be a common smart terminal

    def printEnv(self, format: str):
        if format in ("null", "text"):
            envToDump = {}

            for key, val in os.environ.items():
                if key.startswith("BASH_FUNC_"):
                    continue

                # weird protected env vars
                if key in {"PROFILEREAD"}:
                    continue

                if format == "text" and "\n" in val:
                    log(f"Not adding ${key} to environment since it contains " "a newline character")
                    continue

                envToDump[key] = val

            if format == "null":
                CraftCore.log.info("".join(f"{key}={val}\0" for key, val in envToDump.items()))
            else:
                CraftCore.log.info("\n".join(f"{key}={val}" for key, val in envToDump.items()))

            return

        elif format == "json":
            CraftCore.log.info(json.dumps(dict(os.environ)))

            return

        raise RuntimeError(f"unsupported format: {format}")

    @property
    def version(self):
        return CraftCore.settings.version


helper = SetupHelper()
if __name__ == "__main__":
    helper.run()
