# -*- coding: utf-8 -*-
# Copyright Hannah von Reth <vonreth@kde.org>
# Copyright 2009 Ralf Habacker <ralf.habacker@freenet.de>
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


import io
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

import utils
from Blueprints.CraftPackageObject import CraftPackageObject
from CraftBase import CraftBase
from CraftCore import CraftCore
from CraftOS.osutils import OsUtils
from CraftStandardDirs import CraftStandardDirs
from Utils import CodeSign
from Utils.Arguments import Arguments
from Utils.StageLogger import StageLogger


class BuildSystemBase(CraftBase):
    """provides a generic interface for build systems and implements all stuff for all build systems"""

    PatchableFile = {
        ".service",
        ".pc",
        ".pri",
        ".prl",
        ".cmake",
        ".conf",
        ".sh",
        ".bat",
        ".cmd",
        ".ini",
        ".pl",
        ".pm",
        ".la",
        ".py",
    }

    def __init__(self, package: CraftPackageObject, typeName=""):
        """constructor"""
        CraftBase.__init__(self, package)
        self.supportsNinja = False
        self.supportsCCACHE = CraftCore.settings.getboolean("Compile", "UseCCache", False) and CraftCore.compiler.compiler.isGCCLike
        self.supportsClang = True
        self.buildSystemType = typeName

    @property
    def makeProgram(self) -> Optional[str]:
        if self.subinfo.options.make.supportsMultijob:
            if self.supportsNinja and CraftCore.settings.getboolean("Compile", "UseNinja", False) and (ninja := CraftCore.cache.findApplication("ninja")):
                return ninja
            if ("Compile", "MakeProgram") in CraftCore.settings:
                makeProgram = CraftCore.settings.get("Compile", "MakeProgram")
                CraftCore.log.debug(f"set custom make program: {makeProgram}")
                if makeProgram := CraftCore.cache.findApplication(makeProgram, forceCache=True):
                    return makeProgram
                else:
                    CraftCore.log.warning(f"Failed to find {CraftCore.settings.get('Compile', 'MakeProgram')}")
        elif not self.subinfo.options.make.supportsMultijob:
            if "MAKE" in os.environ:
                del os.environ["MAKE"]

        if OsUtils.isWin():
            if CraftCore.compiler.compiler.isMSVC:
                if self.subinfo.options.make.supportsMultijob and CraftCore.cache.findApplication("jom"):
                    return CraftCore.cache.findApplication("jom")
                else:
                    return CraftCore.cache.findApplication("nmake", forceCache=True)
            elif CraftCore.compiler.compiler.isMinGW:
                return CraftCore.cache.findApplication("mingw32-make")
            else:
                CraftCore.log.critical(f"unknown {CraftCore.compiler} compiler")
        elif OsUtils.isFreeBSD():
            return CraftCore.cache.findApplication("gmake", forceCache=True)
        elif OsUtils.isUnix():
            return CraftCore.cache.findApplication("make", forceCache=True)
        return None

    def configureSourceDir(self):
        """returns source dir used for configure step"""
        # pylint: disable=E1101
        # this class never defines self.source, that happens only
        # in MultiSource.
        sourcedir = self.sourceDir()

        if self.subinfo.hasConfigurePath():
            sourcedir = os.path.join(sourcedir, self.subinfo.configurePath())
        return sourcedir

    def configureOptions(self, defines=""):
        """return options for configure command line"""
        defines = Arguments(defines)
        defines += self.subinfo.options.configure.args

        if self.supportsCCACHE and CraftCore.cache.findApplication("ccache"):
            defines += self.ccacheOptions()
        if CraftCore.compiler.compiler.isClang and self.supportsClang:
            defines += self.clangOptions()
        return defines

    def makeOptions(self, args):
        """return options for make command line"""
        defines = Arguments()
        if self.subinfo.options.make.ignoreErrors:
            defines.append("-i")
        makeProgram = self.makeProgram
        if makeProgram == CraftCore.cache.findApplication("ninja"):
            if CraftCore.debug.verbose() > 0:
                defines.append("-v")
        else:
            if CraftCore.debug.verbose() > 0:
                defines += ["VERBOSE=1", "V=1"]

        if self.subinfo.options.make.supportsMultijob and makeProgram != CraftCore.cache.findApplication("nmake"):
            if (
                makeProgram not in {CraftCore.cache.findApplication("ninja"), CraftCore.cache.findApplication("jom")}
                or ("Compile", "Jobs") in CraftCore.settings
            ):
                defines += [
                    "-j",
                    self.subinfo.options.make.parallelMakeJobs,
                ]

        if args:
            defines.append(args)
        return defines

    def configure(self):
        return True

    def make(self):
        return True

    def install(self) -> bool:
        return self.cleanImage()

    def unittest(self):
        """running unittests"""
        return True

    def ccacheOptions(self):
        return ""

    def clangOptions(self):
        return ""

    def _fixInstallPrefix(self, prefix=CraftStandardDirs.craftRoot()):
        CraftCore.log.debug(f"Begin: fixInstallPrefix {self}: {prefix}")

        def stripPath(path):
            rootPath = os.path.splitdrive(path)[1]
            if rootPath.startswith(os.path.sep) or rootPath.startswith("/"):
                rootPath = rootPath[1:]
            return rootPath

        badPrefix = os.path.join(self.installDir(), stripPath(prefix))

        if os.path.exists(badPrefix) and not os.path.samefile(self.installDir(), badPrefix):
            if not utils.mergeTree(badPrefix, self.installDir()):
                return False

        if stripPath(prefix):
            oldPrefix = self.installDir() / Path(stripPath(prefix)).parts[0]
            if oldPrefix.exists():
                utils.rmtree(os.path.join(self.installDir(), oldPrefix))

        CraftCore.log.debug(f"End: fixInstallPrefix {self}")
        return True

    def patchInstallPrefix(
        self,
        files: list[str],
        oldPaths: Optional[list[Path]] = None,
        newPath: Path = Path(CraftCore.standardDirs.craftRoot()),
    ) -> bool:
        if oldPaths and not isinstance(oldPaths, list):
            oldPaths = [oldPaths]
        elif not oldPaths:
            oldPaths = [Path(self.subinfo.buildPrefix)]

        oldPaths = [Path(x).as_posix() for x in oldPaths]
        newValue = Path(newPath).as_posix().encode()
        for fileName in files:
            fileName = Path(fileName)
            if not fileName.exists():
                CraftCore.log.warning(f"File {fileName} not found.")
                return False
            with fileName.open("rb") as f:
                content = f.read()
            dirty = False
            for oldPath in oldPaths:
                oldPathStr = str(oldPath)
                # absolute path or a msys path starting with a /
                assert os.path.isabs(oldPathStr) or oldPathStr.startswith("/")
                # allow front and backslashes
                oldPathPat = oldPathStr.replace("/", r"[/\\]+")
                # capture firs seperator
                oldPathPat = oldPathPat.replace(r"[/\\]+", r"(/+|\\+)", 1)
                oldPathPat = f"({oldPathPat})"
                oldPathPat = re.compile(oldPathPat.encode())
                for match in set(oldPathPat.findall(content)):
                    dirty = True
                    oldPathStr = match[0]
                    newPathStr = newValue.replace(b"/", match[1])
                    if oldPathStr != newPathStr:
                        CraftCore.log.info(f"Patching {fileName}: replacing {oldPathStr!r} with {newPathStr!r}")
                        content = content.replace(oldPathStr, newPathStr)
                    else:
                        CraftCore.log.debug(f"Skip Patching {fileName}:  prefix is unchanged {newPathStr!r}")
            if dirty:
                with utils.makeTemporaryWritable(fileName):
                    with fileName.open("wb") as f:
                        f.write(content)
        return True

    def __internalPostInstallHandleSymbols(self, binaryFiles):
        with StageLogger("__internalPostInstallHandleSymbols", buffered=True, outputOnFailure=True):
            symbolsPattern = re.compile(r".*{0}$".format(re.escape(CraftCore.compiler.symbolsSuffix)), re.IGNORECASE)

            def symFilter(x: os.DirEntry, root):
                if CraftCore.compiler.platform.isMacOS:
                    if x.is_file():
                        return False
                else:
                    if x.is_dir():
                        return False
                return utils.regexFileFilter(x, root, [symbolsPattern])

            for f in utils.filterDirectoryContent(self.imageDir(), symFilter, lambda x, root: True):
                dest = self.symbolsImageDir() / Path(f).relative_to(self.imageDir())
                if not dest.parent.exists():
                    if not utils.createDir(dest.parent):
                        return False
                if not utils.moveFile(f, dest):
                    return False
            if CraftCore.compiler.compiler.isMSVC:
                # static libs might also have pdbs
                def staticLibsFilter(p: Path):
                    if p.suffix == ".lib":
                        with io.StringIO() as log:
                            utils.system(["lib", "-list", "-nologo", p], stdout=log, logCommand=False)
                            if ".dll" in log.getvalue():
                                return False
                            return True
                    return False

                staticLibs = list(utils.filterDirectoryContent(self.installDir(), lambda x, root: staticLibsFilter(Path(x.path)), lambda x, root: True))
                for f in binaryFiles + staticLibs:
                    pdb = utils.getPDBForBinary(f)
                    if not pdb:
                        CraftCore.log.warning(f"Could not find a PDB for {f}")
                        continue
                    pdbDestination = self.symbolsImageDir() / Path(f).parent.relative_to(self.imageDir()) / os.path.basename(pdb)
                    if not pdbDestination.exists():
                        if not pdb.exists():
                            CraftCore.log.warning(f"PDB {pdb} for {f} does not exist")
                            continue
                        CraftCore.log.info(f"Install pdb: {pdbDestination} for {os.path.basename(f)}")
                        if not utils.copyFile(pdb, pdbDestination, linkOnly=False):
                            return False
            else:
                if not self.subinfo.options.package.disableStriping:
                    groups = {}
                    for f in binaryFiles:
                        f = Path(f)
                        symFileDest = self.symbolsImageDir() / utils.symFileName(f).relative_to(self.imageDir())
                        if symFileDest.exists():
                            continue
                        if not symFileDest.parent.exists() and not utils.createDir(symFileDest.parent):
                            return False
                        dsymBundle = next((p for p in symFileDest.parents if p.suffix == ".dSYM"), symFileDest)
                        groups.setdefault(dsymBundle, []).append((f, symFileDest))

                    def stripGroup(files):
                        stripped = []
                        for f, symFileDest in files:
                            if not utils.strip(f, symFileDest, sign=False):
                                if CraftCore.compiler.platform.isAndroid:
                                    CraftCore.log.warning(f"Failed to strip {f}. Is {f} a host tool?")
                                    continue
                                return None
                            stripped.append(f)
                        return stripped

                    with ThreadPoolExecutor() as executor:
                        results = list(executor.map(stripGroup, groups.values()))
                    if None in results:
                        return False
                    if CraftCore.compiler.platform.isApple:
                        stripped = [f for group in results for f in group]
                        if stripped and not utils.localSignMac(stripped):
                            return False
            return True

    def __patchRpathMac(self, binaryFiles, newPrefix):
        for f in binaryFiles:
            if os.path.islink(f):
                continue
            # replace the old prefix or add it if missing
            craftRpath = os.path.join(newPrefix, "lib")
            oldRpath = os.path.join(self.subinfo.buildPrefix, "lib")
            CraftCore.log.debug(f"Updating rpath for {f}: {oldRpath} -> {craftRpath}")
            with StageLogger("Fix rpath", buffered=True, outputOnFailure=True):
                if not utils.system(
                    [
                        "install_name_tool",
                        "-rpath",
                        oldRpath,
                        craftRpath,
                        f,
                    ],
                    logCommand=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                ):
                    CraftCore.log.debug(f"Adding rpath {craftRpath} to {f}")
                    utils.system(
                        ["install_name_tool", "-add_rpath", craftRpath, f],
                        logCommand=False,
                    )

                # update prefix
                if self.subinfo.buildPrefix != newPrefix:
                    if os.path.splitext(f)[1] in {".dylib", ".so"}:
                        # fix dylib id
                        with io.StringIO() as log:
                            utils.system(["otool", "-D", f], stdout=log, logCommand=False)
                            oldId = log.getvalue().strip().split("\n")
                        # the first line is the file name
                        # the second the id, if we only get one line, there is no id to fix
                        if len(oldId) == 2:
                            oldId = oldId[1].strip()
                            newId = oldId.replace(self.subinfo.buildPrefix, newPrefix)
                            if newId != oldId:
                                if not utils.system(
                                    ["install_name_tool", "-id", newId, f],
                                    logCommand=False,
                                ):
                                    return False

                    # fix dependencies
                    for dep in utils.getLibraryDeps(f):
                        if dep.startswith(self.subinfo.buildPrefix):
                            newDep = dep.replace(self.subinfo.buildPrefix, newPrefix)
                            if newDep != dep:
                                if not utils.system(
                                    ["install_name_tool", "-change", dep, newDep, f],
                                    logCommand=False,
                                ):
                                    return False
        return True

    def __patchRpathLinux(self, binaryFiles, newPrefix):
        patchElf = CraftCore.standardDirs.craftRoot() / "dev-utils/bin/patchelf"
        if not patchElf.exists():
            CraftCore.log.info("Skipping elf patching during bootstrapping")
            return True
        # replace the old prefix or add it if missing
        craftRpath = os.path.join(newPrefix, "lib")

        def patchRpath(f):
            if os.path.islink(f):
                return True
            currentRpath = utils.getRpath(f)
            if currentRpath is None:
                return False
            if not currentRpath:
                return True
            newRpath = currentRpath.copy()
            if self.subinfo.buildPrefix != newPrefix:
                # remove the old prefix
                rPathToRemove = str(Path(self.subinfo.buildPrefix) / "lib")
                if rPathToRemove in newRpath:
                    newRpath.remove(rPathToRemove)
            # add the new prefix
            newRpath.add(craftRpath)
            return utils.updateRpath(f, currentRpath, newRpath)

        with ThreadPoolExecutor() as executor:
            return all(list(executor.map(patchRpath, binaryFiles)))

    def internalPostInstall(self):
        if not super().internalPostInstall():
            return False
        # fix absolute symlinks
        for sym in utils.filterDirectoryContent(
            self.installDir(),
            lambda x, root: x.is_symlink(),
            lambda x, root: True,
            allowBadSymlinks=True,
        ):
            target = Path(os.readlink(sym))
            if target.is_absolute():
                sym = Path(sym)
                target = Path(self.imageDir()) / target.relative_to(CraftCore.standardDirs.craftRoot())
                sym.unlink()
                # we can't use relative_to here
                sym.symlink_to(os.path.relpath(target, sym.parent))

        # a post install routine to fix the prefix (make things relocatable)
        newPrefix = CraftCore.standardDirs.craftRoot().as_posix()
        oldPrefixes = [self.subinfo.buildPrefix]
        if CraftCore.compiler.platform.isWindows:
            oldPrefixes += [OsUtils.toMSysPath(self.subinfo.buildPrefix), str(Path(self.subinfo.buildPrefix))]

        def isPipScript(x):
            # handle special launcher exe that has a python script appended
            return CraftCore.compiler.platform.isWindows and (self.installDir() / "bin/Scripts") in Path(x).parents and utils.isBinary(x.path)

        files = utils.filterDirectoryContent(
            self.installDir(),
            whitelist=lambda x, root: Path(x).suffix.lower() in BuildSystemBase.PatchableFile or utils.isScript(x) or isPipScript(x),
            blacklist=lambda x, root: True,
        )

        if not self.patchInstallPrefix(files, oldPrefixes, newPrefix):
            return False

        binaryFiles = list(
            utils.filterDirectoryContent(
                self.installDir(),
                lambda x, root: utils.isBinary(x.path),
                lambda x, root: True,
            )
        )
        if self.installDir().is_dir():
            if CraftCore.compiler.platform.isMacOS:
                if not self.__patchRpathMac(binaryFiles, newPrefix):
                    return False
            elif CraftCore.compiler.platform.isLinux:
                if not self.__patchRpathLinux(binaryFiles, newPrefix):
                    return False

        # Install pdb files on MSVC if they are not found next to the dll
        # skip if we are a release build or from cache
        if not self.subinfo.isCachedBuild:
            if not utils.cleanDirectory(self.symbolsImageDir()):
                return False
            if not self.__internalPostInstallHandleSymbols(binaryFiles):
                return False

            # sign the binaries before we add them to the cache
            if CraftCore.compiler.platform.isWindows and CraftCore.settings.getboolean("CodeSigning", "SignCache", False):
                if not CodeSign.signWindows(binaryFiles, package=self):
                    return False
        else:
            # restoring from cache
            if CraftCore.compiler.platform.isMacOS:
                # resign files after they are modified
                # we use a local certificate, for distribution the files are properly signed in the package step
                if not utils.localSignMac(binaryFiles):
                    return False

            # sign the binaries if we can.
            # only needed if the cache was not signed
            if CraftCore.compiler.platform.isWindows and not CraftCore.settings.getboolean("CodeSigning", "SignCache", False):
                if not CodeSign.signWindows(binaryFiles, package=self):
                    return False

        return True
