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
import configparser
import datetime
import glob
import os
import re
import subprocess
import sys
import tempfile
from collections import OrderedDict, namedtuple
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

import CraftBase
import utils
from Blueprints.CraftDependencyPackage import CraftDependencyPackage, DependencyType
from Blueprints.CraftPackageObject import BlueprintNotFoundException, CraftPackageObject
from CraftCore import CraftCore
from CraftOS.osutils import OsUtils
from options import UserOptions
from Utils import Copy, CraftTimer, GetFiles
from Utils.CaseInsensitiveDict import CaseInsensitiveDict
from Utils.CraftTitleUpdater import CraftTitleUpdater
from Utils.StageLogger import StageLogger


def __recurseCraft(command: list[str], args: list[str]):
    # command is the essential action, args might get split into multiple calls
    # close the log file and the db
    UserOptions.instance()._save()
    CraftTitleUpdater.instance.stop()
    CraftCore.debug.close()
    if hasattr(CraftCore, "installdb"):
        del CraftCore.installdb
    for args in utils.limitCommandLineLength([sys.executable, sys.argv[0]] + command, args):
        call_env = os.environ.copy()
        call_env["CRAFT_FORCE_RESET"] = "1"
        if not subprocess.call(args, env=call_env) == 0:
            return False
    return True


def doExec(package, action):
    with CraftTimer.Timer("%s for %s" % (action, package), 1):
        CraftCore.debug.step("Action: %s for %s" % (action, package))
        ret = package.instance.runAction(action)
        if not ret:
            if action == "fetch-binary":
                CraftCore.debug.step(f"{package} not found in cache")
                return False
            CraftCore.log.warning(f"Action: {action} for {package}:{package.version} FAILED")
        return ret


# in general it would be nice to handle this with inheritance, but actually we don't wan't a blueprint to be able to change the behaviour of "all"...
def handlePackage(package, buildAction, directTargets):
    with CraftTimer.Timer(f"HandlePackage {package}", 3) as timer, StageLogger(f"{package.path}/{package.name}"):
        status = "succeeded"
        actions = []
        timer.hook = lambda: utils.notify(
            f"Craft {buildAction} {status}",
            f"{package} after {timer}",
            buildAction,
        )
        CraftCore.debug.debug_line()
        CraftCore.debug.step(f"Handling package: {package}, action: {buildAction}")

        if CraftCore.compiler.isCrossCompiling and not CraftCore.compiler.platform.isAndroid:
            CraftCore.debug.debug_line()
            CraftCore.debug.step(f"Handling package: {package}, action: {buildAction} on non-native platform")
            # todo: at least cache the host env....
            if not Copy.copyFile(
                CraftCore.standardDirs.etcDir() / "PristineCraftenv.json", CraftCore.standardDirs.craftHostRoot() / "etc/PristineCraftenv.json"
            ):
                status = "failed"
                return False
            call_env = CaseInsensitiveDict(os.environ)
            call_env["CRAFT_FORCE_RESET"] = "1"
            call_env["craftRoot"] = str(CraftCore.standardDirs.craftHostRoot() / "craft")
            if not utils.systemWithoutShell([sys.executable, CraftCore.standardDirs.craftHostRoot() / "craft/bin/craft.py", package], env=call_env):
                status = "failed"
                return False
            CraftCore.debug.debug_line()

        if buildAction in ["all", "update"]:
            if CraftCore.settings.getboolean("Packager", "UseCache", "False"):
                if doExec(package, "fetch-binary"):
                    return True
            if buildAction == "all":
                actions = [
                    "fetch",
                    "unpack",
                    "configure",
                    "make",
                    "cleanimage",
                    "install",
                    "post-install",
                ]
                if CraftCore.settings.getboolean("ContinuousIntegration", "ClearBuildFolder", False):
                    actions += ["cleanbuild"]
                actions += ["qmerge", "post-qmerge"]
                if CraftCore.settings.getboolean("Packager", "CreateCache"):
                    onlyDirect = CraftCore.settings.getboolean("Packager", "CacheDirectTargetsOnly")
                    if not onlyDirect or (onlyDirect and package in directTargets):
                        actions += ["package"]
            elif buildAction == "update":
                actions = ["update"]
        elif buildAction == "compile":
            actions = ["configure", "make"]
        else:
            actions = [buildAction]
        for action in actions:
            with StageLogger(f"{package.path}/{action}", buffered=action == "package") as log:
                # the log is buffered as we might package the logs themselves during the creation of the cache
                # once we are done, we can still persist the log step
                if log.buffered:
                    log.persistBufferOnClose = True
                if not doExec(package, action):
                    if StageLogger.isOutputOnFailure():
                        log.dump()
                    # report failure in timer.hook
                    status = "failed"
                    return False
        return True


def _effectiveAction(package, action: str) -> str:
    if action == "install-deps":
        return "all"
    if action == "update" and not package.isLatestVersionInstalled:
        return "all"
    return action


def _prefetch(package, action: str):
    try:
        with StageLogger.separateThreadLogs(), GetFiles.quietDownloads(), StageLogger(f"{package.path}/prefetch"):
            CraftCore.log.debug(f"Prefetching {package}")
            package.instance.prefetch(sources=action == "all")
    except Exception as e:
        CraftCore.log.debug(f"Prefetching {package} failed: {e}", exc_info=True)


def resolvePackage(packageNames: list[str], version: Optional[str] = None) -> list[CraftPackageObject]:
    package = CraftPackageObject(None)

    def resolveChildren(child):
        if child.isCategory():
            for c in child.children.values():
                resolveChildren(c)
        else:
            if version:
                UserOptions.addPackageOption(child, "version", version)
            package.children[child.name] = child

    for packageName in packageNames:
        child = CraftPackageObject.get(packageName)
        if not child:
            raise BlueprintNotFoundException(packageName)
        resolveChildren(child)
    return package


def setOption(packageNames: list[str], option: str) -> bool:
    if "=" not in option:
        CraftCore.log.error(f"Invalid option {option}")
        return False
    key, value = option.split("=", 1)
    for name in packageNames:
        package = CraftPackageObject.get(name)
        if not package:
            raise BlueprintNotFoundException(name)
        # create instance to make sure options are registered
        # version is a special case, it is build in and a non existing version causes an error during construction
        # skipping the check allows to replace an invalid version
        if package.source:
            _ = package.instance
        options = UserOptions.get(package)
        if not options.setOption(key, value):
            return False
        CraftCore.log.info(f"[{package}]\n{key}={getattr(options, key)}")
    return True


def addBlueprintsRepository(url: str) -> bool:
    templateDir = os.path.join(CraftCore.standardDirs.craftBin(), "..", "internal_blueprints")
    with tempfile.TemporaryDirectory() as tmp:
        iniPath = os.path.join(tmp, "version.ini")
        parser = configparser.ConfigParser()
        parser.read(iniPath)
        parser.add_section("General")
        parser["General"]["branches"] = "master"
        parser["General"]["defaulttarget"] = "master"
        parser["General"]["gitUrl"] = url
        with open(iniPath, "wt", encoding="UTF-8") as out:
            parser.write(out)
        CraftCore.settings.set("Blueprints", "Locations", templateDir)
        CraftCore.settings.set("InternalTemp", "add-bluprints-template.ini", iniPath)
        pkg = CraftPackageObject.get("add-bluprints-template")
        if pkg._instance:
            # reset the pkg to pick up the values
            del pkg._instance
            pkg._instance = None
        return handlePackage(pkg, "fetch", [])


def destroyCraftRoot() -> bool:
    OsUtils.killProcess(prefix=CraftCore.standardDirs.craftRoot() / "bin")
    settingsFiles = {"kdesettings.ini", "CraftSettings.ini", "BlueprintSettings.ini", "PristineCraftenv.json"}
    dirsToKeep = [
        CraftCore.standardDirs.downloadDir(),
        CraftCore.standardDirs.craftBin().parent,
        CraftCore.standardDirs.blueprintRoot(),
        CraftCore.standardDirs.etcDir() / "virtualenv/craft",
    ]
    # dirs with possible interesting sub dirs
    maybeKeepDir = [
        CraftCore.standardDirs.craftRoot(),
        CraftCore.standardDirs.etcDir(),
        CraftCore.standardDirs.etcDir() / "blueprints",  # might contain blueprintRoot
        CraftCore.standardDirs.etcDir() / "virtualenv",
    ]

    def deleteEntry(path):
        if utils.OsUtils.isLink(path):
            CraftCore.log.debug(f"Skipping symlink {path}")
            return
        if os.path.isdir(path):
            if any(os.path.exists(x) and os.path.samefile(path, x) for x in maybeKeepDir):
                CraftCore.log.debug(f"Path {path} in maybeKeepDir")
                for entry in os.listdir(path):
                    deleteEntry(os.path.join(path, entry))
            elif any(os.path.exists(x) and os.path.samefile(path, x) for x in dirsToKeep):
                CraftCore.log.debug(f"Path {path} in dirsToKeep")
            else:
                utils.cleanDirectory(path)
                utils.OsUtils.rmDir(path, True)
        else:
            if os.path.basename(path) not in settingsFiles:
                utils.OsUtils.rm(path, True)

    del CraftCore.installdb
    deleteEntry(CraftCore.standardDirs.craftRoot())
    return True


def unShelve(shelve, args):
    parser = configparser.ConfigParser(allow_no_value=True)
    parser.read(shelve, encoding="UTF-8")
    listVersion = 1
    blueprintRepositories = []
    if "General" in parser:
        listVersion = int(parser["General"].get("version", listVersion))
        blueprintRepositories = CraftCore.settings._parseList(parser["General"].get("blueprintRepositories", ""))
    for repo in blueprintRepositories:
        if not addBlueprintsRepository(repo):
            return False
    Info = namedtuple("Info", "version revision")
    packages = {}  # type: Info
    if listVersion == 1:
        for sections in parser.keys():
            for packageName in parser[sections]:
                packages[packageName] = Info(parser[sections].get(packageName, None), None)
    elif listVersion == 2:
        for p, s in parser.items():
            if p in {"General", "DEFAULT"}:
                continue
            packages[p] = Info(
                s.get("version", None),
                s.get("revision", None),
            )

    settings = UserOptions.instance().settings
    for p, info in packages.items():
        if (info.version or info.revision) and not settings.has_section(p):
            settings.add_section(p)
        if info.version:
            settings[p]["version"] = info.version
        if info.revision:
            settings[p]["revision"] = info.revision
    # bootstrap craft first
    opt = []
    skip = False
    for o in sys.argv[1:]:
        if not skip:
            if o in {"--list-file", "--unshelve"}:
                skip = True
                continue
            opt.append(o)
        skip = False

    if args.probe:
        return __recurseCraft(["--check-cache"] + opt, list(packages.keys()))

    # first lets check out the blueprints before we setup the rest
    updateCommand = ["--update"] + opt
    # workaround
    # we use craft to update the blueprints, to prevent config issues with blueprints we disable them
    # this is only a subsection of categories prone to act up
    for category in ["virtual", "libs", "dev-utils"]:
        updateCommand += ["--options", f"{category}.ignored=True"]
    if not __recurseCraft(updateCommand, ["craft"]):
        return False
    # ensure we are properly bootstrapped
    if not __recurseCraft(opt, ["craft"]):
        return False
    return __recurseCraft(opt, list(packages.keys()))


def checkCache(packageNames: list[str]) -> bool:
    missing = []
    knownPackages = []
    for name in packageNames:
        if not CraftPackageObject.get(name):
            CraftCore.log.warning(f"{name} is not known to Craft, assuming it requires a rebuild")
            missing.append(name)
        else:
            knownPackages.append(name)
    for package in CraftDependencyPackage(resolvePackage(knownPackages)).getDependencies(depType=DependencyType.All):
        if not package.name:
            continue
        # registerOptions of the blueprint might restrict the supported platforms
        package.instance
        if not package.categoryInfo.isActive:
            CraftCore.log.info(f"Skipping {package} as it is not supported on this platform")
            continue
        if package.isIgnored():
            CraftCore.log.info(f"Skipping {package} as it is ignored")
            continue
        if package.subinfo.options.package.disableBinaryCache:
            CraftCore.log.info(f"Skipping {package} as it does not use the binary cache")
            continue
        if not package.instance.isInBinaryCache():
            missing.append(package.path)
    if missing:
        CraftCore.debug.printOut(f"Packages requiring a rebuild: {' '.join(missing)}")
    else:
        CraftCore.debug.printOut("No packages require a rebuild")
    return True


def shelve(target: str):
    target = Path(target)
    CraftCore.log.info(f"Creating shelve: {target}")
    listFile = configparser.ConfigParser(allow_no_value=True)
    updating = target.exists()
    if updating:
        listFile.read(target, encoding="UTF-8")
        oldSections = set(listFile.sections())
        if "General" in oldSections:
            oldSections.remove("General")
    if not listFile.has_section("General"):
        listFile.add_section("General")
    listFile["General"]["version"] = "2"
    blueprintRepos = []
    for p in CraftPackageObject.get("craft").children.values():
        if p.path in {"craft/craft-core", "craft/craftmaster"}:
            continue
        blueprintRepos.append(p.instance.repositoryUrl())
    listFile["General"]["blueprintRepositories"] = ";".join(blueprintRepos)
    reDate = re.compile(r"\d\d\d\d\.\d\d\.\d\d")

    def _set(package, key: str, value: str):
        if updating:
            old = package.get(key, value)
            if old != value:
                CraftCore.log.info(f"Updating {package.name} {key}: {old} -> {value}")
        package[key] = value

    newPackages = set()
    for package, version, revision in CraftCore.installdb.getDistinctInstalled():
        packageObject = CraftPackageObject.get(package)
        if not packageObject:
            CraftCore.log.warning(f"{package} is no longer known to Craft, it will not be added to the list")
            continue
        if not packageObject.subinfo.shelveAble:
            continue
        if not listFile.has_section(package):
            listFile.add_section(package)
        if updating:
            newPackages.add(package)
        package = listFile[package]
        # TODO: clean our database
        patchLvl = version.split("-", 1)
        if len(patchLvl) == 2:
            # have we encoded a date or a patch lvl?
            clean = packageObject.subinfo.options.dailyUpdate and bool(reDate.match(patchLvl[1]))
            # mirror CraftBase.version, the category patch level is applied even if the target has no patch level
            expectedPatchLvl = int(packageObject.subinfo.patchLevel.get(patchLvl[0], 0)) + packageObject.categoryInfo.patchLevel
            if packageObject.subinfo.options.dynamic.patchLevel:
                expectedPatchLvl += int(packageObject.subinfo.options.dynamic.patchLevel)
            clean |= str(expectedPatchLvl) == patchLvl[1]
            if clean:
                version = patchLvl[0]
        _set(package, "version", version)
        if version != packageObject.subinfo.defaultTarget:
            CraftCore.debug.printOut(f"For {packageObject} {version} is an update availible: {packageObject.subinfo.defaultTarget}")
        if revision:
            # sadly we combine the revision with the branch "master-1234ac"
            revParts = revision.split("-", 1)
            if len(revParts) == 2:
                _set(package, "revision", revParts[1])
    if updating:
        removed = oldSections - newPackages
        added = newPackages - oldSections
        CraftCore.log.info(f"The following packages where removed from {target}: {removed}")
        CraftCore.log.info(f"The following packages where added to {target}: {added}")
    utils.createDir(target.parent)
    listFile._sections = OrderedDict(sorted(listFile._sections.items(), key=lambda k: k[0]))
    with open(target, "wt", encoding="UTF-8") as out:
        listFile.write(out)
    return True


def packageIsOutdated(package):
    installed = CraftCore.installdb.getInstalledPackages(package)
    if not installed:
        return True
    for pack in installed:
        version = pack.getVersion()
        if not version:
            continue
        cacheVersion = pack.getCacheVersion()
        if cacheVersion and cacheVersion != CraftBase.CraftBase.cacheVersion():
            # can only happen for packages installed from cache
            return True
        return package.version != version


def invoke(command: str, directTargets: list[CraftPackageObject]) -> bool:
    args = {}
    key = command
    argsPattern = re.compile(r"(.+)\((.*)\)")
    argsMatch = argsPattern.findall(command)
    if argsMatch:
        key = argsMatch[0][0]
        args = eval(f"dict({','.join(argsMatch[0][1:])})")
    subs = key.split(".")
    for p in directTargets:
        instance = p.instance
        path = []
        for sub in subs:
            path += [sub]
            if hasattr(instance, sub):
                attr = getattr(instance, sub)
                if callable(attr):
                    instance = attr(**args)
                else:
                    instance = attr
            else:
                CraftCore.debug.printOut(f"{p} has no member {'.'.join(path)}", file=sys.stderr)
                return False
        CraftCore.log.debug(f"--get {command} on {p} -> {type(instance)}:{instance}")
        CraftCore.debug.printOut(instance)
    return True


def run(package: list[CraftPackageObject], action: str, args) -> bool:
    if package.isIgnored():
        CraftCore.log.info(f"Skipping package because it has been ignored: {package}")
        return True
    directTargets = package.children.values()
    CraftCore.state.directTargets = directTargets

    if action == "get":
        return invoke(args.get, directTargets)
    elif action == "install-to-desktop":
        return installToDektop(directTargets)
    elif action == "print-files":
        return printFiles(directTargets)
    elif action == "check-for-updates":
        return checkForUpdates(directTargets)
    elif args.resolve_deps or action in ["all", "install-deps", "update"]:
        # work on the dependencies
        depPackage = CraftDependencyPackage(package)
        if args.resolve_deps:
            if not args.resolve_deps.capitalize() in DependencyType.__members__:
                CraftCore.log.error(f"Invalid dependency type {args.resolve_deps}, valid types are {DependencyType.__members__}")
                return False
            depType = DependencyType.__getitem__(args.resolve_deps.capitalize())
        elif action == "install-deps":
            depType = DependencyType.Both
        else:
            depType = DependencyType.All
        depList = depPackage.getDependencies(depType=depType)

        for p in directTargets:
            # print if a direct target is disabled
            # do it after the dependencies are initialised
            if p.isIgnored():
                if not p.categoryInfo.isActive:
                    CraftCore.log.warning(f"Ignoring: {p} as it is not supported on your platform/compiler")

        packages = []
        if not args.resolve_deps:
            for item in depList:
                if not item.name:
                    continue  # are we a real package
                if (item in directTargets and (args.ignoreInstalled or (action == "update" and item.subinfo.hasSvnTarget()))) or packageIsOutdated(item):
                    packages.append(item)
                    CraftCore.log.debug(f"dependency: {item}")
                elif item in directTargets:
                    CraftCore.debug.step(f"{item} is up to date, nothing to do")
        else:
            packages = depList
        if not packages:
            CraftCore.log.debug("<none>")

        if action == "install-deps":
            # we don't intend to build the package itself
            for x in directTargets:
                packages.remove(x)

        CraftTitleUpdater.usePackageProgressTitle(packages)
        with ThreadPoolExecutor(max_workers=1) as prefetcher:
            pendingPrefetch = None
            while packages:
                info = packages[0]
                # in case we only want to see which packages are still to be build, simply return the package name
                if args.probe:
                    CraftCore.log.warning(f"pretending {info}: {info.version}")
                else:
                    if CraftCore.settings.ciMode:
                        CraftCore.debug.debug_line()
                        CraftCore.log.info(f"Status: {datetime.datetime.now(datetime.timezone.utc).strftime('%H:%M:%S UTC')} {CraftTitleUpdater.instance}")
                    else:
                        CraftTitleUpdater.instance.updateTitle()
                    action = _effectiveAction(info, action)

                    if pendingPrefetch:
                        if not pendingPrefetch.done():
                            CraftCore.log.info(f"Waiting for the download of {info}")
                        pendingPrefetch.result()
                        pendingPrefetch = None
                    if len(packages) > 1 and action in {"all", "update"}:
                        pendingPrefetch = prefetcher.submit(_prefetch, packages[1], _effectiveAction(packages[1], action))

                    if not handlePackage(info, action, directTargets=directTargets):
                        CraftCore.log.error(f"fatal error: package {info} {action} failed")
                        return False
                packages.pop(0)
    else:
        for info in directTargets:
            if not handlePackage(info, action, directTargets=directTargets):
                return False

    CraftCore.debug.new_line()
    return True


def cleanBuildFiles(cleanArchives, cleanImages, cleanInstalledImages, cleanBuildDir, packages):
    cleanupDirs = []
    for p in packages:
        package = CraftPackageObject.get(p.path)
        if not package or package.isCategory():
            continue
        CraftCore.log.debug(f"Checking package for unused files: {p.path}")
        instance = package.instance
        version = instance.version

        if version:
            imageGlob = str(instance.imageDir()).replace(version, "*")
        else:
            imageGlob = str(instance.imageDir())

        # image directories
        if cleanImages:
            for dir in glob.glob(imageGlob):
                if package.isInstalled and not cleanInstalledImages:
                    if Path(dir) in [instance.imageDir(), instance.symbolsImageDir()]:
                        continue
                cleanupDirs.append(dir)

        # archive directory
        if cleanArchives and os.path.exists(instance.archiveDir()):
            cleanupDirs.append(instance.archiveDir())

        # build directory
        if cleanBuildDir:
            cleanupDirs.append(instance.buildDir())

    for dir in cleanupDirs:
        if os.path.isdir(dir):
            CraftCore.log.info(f"Cleaning: {Path(dir).resolve()}")
            utils.cleanDirectory(dir)


def upgrade(packages, args) -> bool:
    if packages.children:
        deps = CraftDependencyPackage(packages)
    else:
        deps = CraftDependencyPackage(CraftPackageObject(None))
        for packageName, _, _ in CraftCore.installdb.getDistinctInstalled():
            p = CraftPackageObject.get(packageName)
            # package in the db might have been renamed and has no blueprint anymore
            if p:
                deps.children[p.path] = p.path
    packageList = deps.getDependencies()
    return __recurseCraft([], ["-i", "--options", "virtual.ignored=True", "craft"]) and __recurseCraft(["--update"], [x.path for x in packageList])


def installToDektop(packages):
    CraftCore.settings.set("Packager", "PackageType", "DesktopEntry")
    for p in packages:
        if not p.instance.createPackage():
            return False
    return True


def printFiles(packages):
    for p in packages:
        packageList = CraftCore.installdb.getInstalledPackages(p)
        for package in packageList:
            fileList = package.getFiles()
            fileList.sort()
            for file in fileList:
                CraftCore.log.info(file[0])
    return True


def checkForUpdates(packages):
    for package in packages:
        if package.instance.releaseMonitorUpdateAvailable:
            CraftCore.log.info(f"{package}: New version available {package.instance.version} -> {package.instance.latestVersion}.")
        else:
            CraftCore.log.info(f"{package}: No update available.")
    return True
