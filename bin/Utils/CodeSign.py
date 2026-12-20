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
import fnmatch
import hashlib
import io
import json
import os
import plistlib
import re
import secrets
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Union

import utils
from CraftCore import CraftCore
from CraftOS.osutils import LockFile
from CraftSetupHelper import SetupHelper
from Utils import CraftChoicePrompt
from Utils.StageLogger import StageLogger


def signWindows(fileNames: Union[Path, str], package=None) -> bool:
    if not CraftCore.settings.getboolean("CodeSigning", "Enabled", False):
        return True
    if not CraftCore.compiler.platform.isWindows:
        CraftCore.log.warning("Code signing is currently only supported on Windows")
        return True

    if package and "PipPackageBase" in [x.__name__ for x in package.__class__.__bases__]:
        filteredNames = []
        for f in fileNames:
            f = Path(f)
            if f.parent.name == "Scripts" and f.parent.parent.name == "bin":
                CraftCore.log.warning(f"Skip singing of {f}, the python script files are not signable")
                continue
            filteredNames.append(f)
        fileNames = filteredNames

    if not fileNames:
        return True

    with StageLogger("SignWindows", buffered=True, outputOnFailure=True):
        customCommand = CraftCore.settings.get("CodeSigning", "WindowsCustomSignCommand", "")
        if customCommand:
            return __signWindowsWithCustomCommand(customCommand, fileNames)
        else:
            return __signWindowsWithSignTool(fileNames)


def __signWindowsWithSignTool(fileNames: Union[Path, str]) -> bool:
    signTool = CraftCore.cache.findApplication("signtool", forceCache=True)
    if not signTool:
        env = SetupHelper.getMSVCEnv()
        signTool = CraftCore.cache.findApplication("signtool", env["PATH"], forceCache=True)
    if not signTool:
        CraftCore.log.warning("Code signing requires a VisualStudio installation")
        return False

    command = [
        signTool,
        "sign",
        "/tr",
        "http://timestamp.digicert.com",
        "/td",
        "SHA256",
        "/fd",
        "SHA256",
        "/a",
    ]
    certFile = CraftCore.settings.get("CodeSigning", "Certificate", "")
    subjectName = CraftCore.settings.get("CodeSigning", "CommonName", "")
    certProtected = CraftCore.settings.getboolean("CodeSigning", "Protected", False)
    kwargs = dict()
    if certFile:
        command += ["/f", certFile]
    if subjectName:
        command += ["/n", subjectName]
    if certProtected:
        password = CraftChoicePrompt.promptForPassword(
            message="Enter the password for your package signing certificate",
            key="WINDOWS_CODE_SIGN_CERTIFICATE_PASSWORD",
        )
        command += ["/p", password]
        kwargs["secret"] = [password]
    if True or CraftCore.debug.verbose() > 0:
        command += ["/v"]
    else:
        command += ["/q"]
    for args in utils.limitCommandLineLength(command, fileNames):
        if not utils.system(args, **kwargs):
            return False
    return True


def __signWindowsWithCustomCommand(customCommand: str, fileNames: Union[Path, str]) -> bool:
    CraftCore.log.info("Signing with custom command")
    cmd = shlex.split(customCommand)
    if "%F" in cmd:
        filelistFile = None
        try:
            filelistContent = b"\n".join(str(name).encode() for name in fileNames)
            filelistFile = tempfile.NamedTemporaryFile(prefix="sign-filelist-", delete=False)
            filelistFile.write(filelistContent)
            filelistFile.write(b"\n")
            filelistFile.close()
            cmd = [filelistFile.name if s == "%F" else s for s in cmd]
            if not utils.system(cmd):
                return False
        finally:
            if filelistFile is not None:
                try:
                    os.unlink(filelistFile.name)
                except FileNotFoundError:
                    pass
    else:
        cmd += fileNames
        if not utils.system(cmd):
            return False

    return True


class _MacSignScope(LockFile, utils.ScopedEnv):
    __REAL_HOME = None

    def __init__(self):
        LockFile.__init__(self, "keychainLock")
        # ci setups tend to mess with the env and we need the users real home
        if not _MacSignScope.__REAL_HOME:
            user = subprocess.getoutput("id -un")
            _MacSignScope.__REAL_HOME = Path("/Users") / user
        utils.ScopedEnv.__init__(self, {"HOME": str(_MacSignScope.__REAL_HOME)})
        self.certFileApplication = CraftCore.settings.get("CodeSigning", "MacCertificateApplication", "")
        self.certFilesInstaller = CraftCore.settings.get("CodeSigning", "MacCertificateInstaller", "")

        # FIXME: loginKeychain is misleading - it doesn't need to be login.keychain
        if self._useCertFile:
            self.loginKeychain = f"craft-{secrets.token_urlsafe(16)}.keychain"
        else:
            self.loginKeychain = CraftCore.settings.get(
                "CodeSigning",
                "MacKeychainPath",
                os.path.expanduser("~/Library/Keychains/login.keychain"),
            )
        self._defaultKeychains = None

    @property
    def _useCertFile(self):
        return self.certFileApplication or self.certFilesInstaller

    def _setDefaultKeyChains(self):
        """
        Set the default keychains to include the login keychain.
        """
        with io.StringIO() as out:
            if not utils.system(
                ["security", "list-keychains", "-d", "user"],
                stdout=out,
            ):
                CraftCore.log.error("Failed to get default keychain.")
                return False
            self._defaultKeychains = [shlex.split(line.strip())[0] for line in out.getvalue().strip().split("\n")]
        if not self._defaultKeychains:
            CraftCore.log.error("No default keychains found.")
            return False
        if self.loginKeychain in self._defaultKeychains:
            CraftCore.log.error("Keychain is already in default keychains.")
            self._defaultKeychains = None
            return True
        if not utils.system(
            ["security", "list-keychains", "-d", "user", "-s"] + self._defaultKeychains + [self.loginKeychain],
            stdout=subprocess.DEVNULL,
        ):
            CraftCore.log.error("Failed to add keychain to default keychains.")
            return False
        return True

    def __unlock(self):
        if self._useCertFile:
            password = secrets.token_urlsafe(16)
            if not utils.system(
                ["security", "create-keychain", "-p", password, self.loginKeychain],
                stdout=subprocess.DEVNULL,
                secret=[password],
            ):
                return False
            if not self._setDefaultKeyChains():
                return False

            def importCert(cert, pwKey):
                pw = CraftChoicePrompt.promptForPassword(
                    message=f"Enter the password for certificate: {Path(cert).name}",
                    key=pwKey,
                )
                return utils.system(
                    [
                        "security",
                        "import",
                        cert,
                        "-k",
                        self.loginKeychain,
                        "-P",
                        pw,
                        "-T",
                        "/usr/bin/codesign",
                        "-T",
                        "/usr/bin/productsign",
                    ],
                    stdout=subprocess.DEVNULL,
                    secret=[password, pw],
                )

            if self.certFileApplication:
                if not importCert(self.certFileApplication, "MAC_CERTIFICATE_APPLICATION_PASSWORD"):
                    return False
            if self.certFilesInstaller:
                if not importCert(self.certFilesInstaller, "MAC_CERTIFICATE_INSTALLER_PASSWORD"):
                    return False
            if not utils.system(
                [
                    "security",
                    "set-key-partition-list",
                    "-S",
                    "apple-tool:,apple:,codesign:",
                    "-s",
                    "-k",
                    password,
                    self.loginKeychain,
                ],
                stdout=subprocess.DEVNULL,
                secret=[password],
            ):
                CraftCore.log.error("Failed to set key partition list.")
                return False
        else:
            if CraftCore.settings.getboolean("CodeSigning", "Protected", False):
                password = CraftChoicePrompt.promptForPassword(
                    message="Enter the password for your signing keychain",
                    key="MAC_KEYCHAIN_PASSWORD",
                )
                if not self._setDefaultKeyChains():
                    return False
                if not utils.system(
                    ["security", "unlock-keychain", "-p", password, self.loginKeychain],
                    stdout=subprocess.DEVNULL,
                    secret=[password],
                ):
                    CraftCore.log.error("Failed to unlock keychain.")
                    return False
        return True

    def __enter__(self):
        LockFile.__enter__(self)
        utils.ScopedEnv.__enter__(self)
        if not self.__unlock():
            raise Exception("Failed to setup keychain")
            return None
        return self

    def __exit__(self, exc_type, exc_value, trback):
        if self._useCertFile:
            utils.system(["security", "delete-keychain", self.loginKeychain])
        if self._defaultKeychains:
            if not utils.system(
                ["security", "list-keychains", "-d", "user", "-s"] + self._defaultKeychains,
                stdout=subprocess.DEVNULL,
            ):
                raise Exception("Failed to reset default keychain.")
        utils.ScopedEnv.__exit__(self, exc_type, exc_value, trback)
        LockFile.__exit__(self, exc_type, exc_value, trback)


def __verifyMacApp(appPath: Path):
    # Verify signature
    if not utils.system(["codesign", "--display", "--verbose", appPath]):
        return False

    if not utils.system(["codesign", "--verify", "--verbose", "--strict", "--deep", appPath]):
        return False
    return True


def __signMacApp(appPath: Path, scope: _MacSignScope):
    CraftCore.log.info(f"Sign {appPath}")
    devID = CraftCore.settings.get("CodeSigning", "MacDeveloperId")
    bundlePattern = re.compile(r".*(\.app|\.framework)$", re.IGNORECASE)
    # get all bundles, as we specify handleAppBundleAsFile we will not yet get nested bundles
    for bun in utils.filterDirectoryContent(
        appPath,
        whitelist=lambda x, root: bundlePattern.match(x.path),
        blacklist=lambda x, root: True,
        handleAppBundleAsFile=True,
    ):
        if not __signMacApp(Path(bun), scope):
            return False

    # all files in the bundle
    def bundeFilter(x, root):
        return not Path(x.path).is_symlink() and not bundlePattern.match(x.path)

    # we can only sign non binary files in Resources, else they get stored in the
    # extended attributes and might get lost during deployment
    # TODO: allow for dmg?
    # https://github.com/packagesdev/packages/issues/65
    if "Contents/Resources" not in str(appPath):

        def filter(x, root):
            return bundeFilter(x, root) and utils.isBinary(x.path)

    else:
        filter = bundeFilter

    binaries = list(
        utils.filterDirectoryContent(
            appPath,
            whitelist=lambda x, root: filter(x, root),
            blacklist=lambda x, root: True,
            handleAppBundleAsFile=True,
        )
    )

    mainApp = appPath / "Contents/MacOS" / appPath.name.split(".")[0]
    if str(mainApp) in binaries:
        binaries.remove(str(mainApp))
    signCommand = [
        "codesign",
        "--keychain",
        scope.loginKeychain,
        "--sign",
        f"Developer ID Application: {devID}",
        "--force",
        "--preserve-metadata=identifier,entitlements",
        "--options",
        "runtime",
        "--verbose=99",
        "--timestamp",
    ]
    for command in utils.limitCommandLineLength(signCommand, binaries):
        if not utils.system(command):
            return False
    if not utils.system(signCommand + ["--deep", appPath]):
        return False

    return __verifyMacApp(appPath)


def signMacApp(appPath: Path):
    if not CraftCore.settings.getboolean("CodeSigning", "Enabled", False):
        return utils.localSignMac([appPath])

    with StageLogger("SignMacApp", buffered=True, outputOnFailure=True):
        customComand = CraftCore.settings.get("CodeSigning", "MacCustomSignCommand", "")
        if customComand:
            CraftCore.log.info(f"Sign {appPath} with custom command")
            cmd = shlex.split(customComand)
            cmd += [str(appPath)]
            if not utils.system(cmd):
                return False

            if __verifyMacApp(appPath):
                CraftCore.log.info(f"Signature of {appPath} was successfully verified")
            else:
                CraftCore.log.warning(f"Signature verification of {appPath} failed!")
            return True
        else:
            # special case, two independent setups of craft might want to sign at the same time and only one keychain can be unlocked at a time
            with _MacSignScope() as scope:
                return __signMacApp(appPath, scope)


def __loadIOSProvisioningProfile(profilePath: Path) -> dict:
    result = subprocess.run(["security", "cms", "-D", "-i", profilePath], capture_output=True)
    if result.returncode != 0:
        CraftCore.log.error(f"Failed to read the provisioning profile {profilePath}: {result.stderr.decode(errors='replace')}")
        return None
    return plistlib.loads(result.stdout)


def __findIOSSigningIdentity(profile: dict, keychain: str) -> str:
    fingerprints = {hashlib.sha1(cert).hexdigest().upper() for cert in profile.get("DeveloperCertificates", [])}
    result = subprocess.run(["security", "find-identity", "-v", "-p", "codesigning", keychain], capture_output=True, text=True)
    for line in result.stdout.splitlines():
        match = re.match(r"\s*\d+\)\s+([0-9A-F]{40})\s", line)
        if match and match.group(1) in fingerprints:
            return match.group(1)
    CraftCore.log.error(f"None of the certificates of the provisioning profile {profile.get('Name')} has a signing identity in {keychain}")
    return None


def __signIOSApp(appPath: Path, scope: _MacSignScope) -> bool:
    profilePath = CraftCore.settings.get("CodeSigning", "IOSProvisioningProfile", "")
    if not profilePath:
        CraftCore.log.error("Signing an iOS app requires [CodeSigning]IOSProvisioningProfile")
        return False
    profile = __loadIOSProvisioningProfile(Path(profilePath))
    if not profile:
        return False
    identity = __findIOSSigningIdentity(profile, scope.loginKeychain)
    if not identity:
        return False

    with (appPath / "Info.plist").open("rb") as info:
        bundleId = plistlib.load(info)["CFBundleIdentifier"]
    profileEntitlements = profile["Entitlements"]
    appId = f"{profile['ApplicationIdentifierPrefix'][0]}.{bundleId}"
    if not fnmatch.fnmatchcase(appId, profileEntitlements["application-identifier"]):
        CraftCore.log.error(f"The provisioning profile {profile.get('Name')} ({profileEntitlements['application-identifier']}) does not cover {appId}")
        return False
    entitlements = {
        "application-identifier": appId,
        "com.apple.developer.team-identifier": profile["TeamIdentifier"][0],
        "get-task-allow": profileEntitlements.get("get-task-allow", False),
    }

    CraftCore.log.info(f"Sign {appPath} for {appId} with {profile.get('Name')}")
    if not utils.copyFile(profilePath, appPath / "embedded.mobileprovision", linkOnly=False):
        return False
    signCommand = ["codesign", "--keychain", scope.loginKeychain, "--sign", identity, "--force", "--timestamp=none", "--verbose=99"]
    for nested in sorted(appPath.glob("Frameworks/*")):
        if nested.suffix in {".framework", ".dylib"}:
            if not utils.system(signCommand + [nested]):
                return False
    with tempfile.TemporaryDirectory() as tmp:
        entitlementsFile = Path(tmp) / "entitlements.plist"
        with entitlementsFile.open("wb") as out:
            plistlib.dump(entitlements, out)
        if not utils.system(signCommand + ["--entitlements", entitlementsFile, "--generate-entitlement-der", appPath]):
            return False
    return utils.system(["codesign", "--verify", "--strict", "--verbose=2", appPath])


def signIOSApp(appPath: Path) -> bool:
    if not CraftCore.settings.getboolean("CodeSigning", "Enabled", False):
        return utils.localSignMac([appPath])
    with StageLogger("SignIOSApp", buffered=True, outputOnFailure=True):
        with _MacSignScope() as scope:
            return __signIOSApp(appPath, scope)


def __signMacPackage(packagePath: Path, scope: _MacSignScope):
    CraftCore.log.info(f"Sign {packagePath}")
    devID = CraftCore.settings.get("CodeSigning", "MacDeveloperId")

    if packagePath.name.endswith(".dmg"):
        # sign dmg
        if not utils.system(
            [
                "codesign",
                "--force",
                "--keychain",
                scope.loginKeychain,
                "--sign",
                f"Developer ID Application: {devID}",
                "--timestamp",
                packagePath,
            ]
        ):
            return False

        if CraftCore.settings.get("CodeSigning", "MacAppleID", ""):
            if not __notarizeMacPackage(packagePath):
                return False

        # verify dmg signature
        return utils.system(
            [
                "spctl",
                "-a",
                "-t",
                "open",
                "--context",
                "context:primary-signature",
                packagePath,
            ]
        )
    else:
        # sign pkg
        packagePathTmp = f"{packagePath}.sign"
        if not utils.system(
            [
                "productsign",
                "--keychain",
                scope.loginKeychain,
                "--sign",
                f"Developer ID Installer: {devID}",
                "--timestamp",
                packagePath,
                packagePathTmp,
            ]
        ):
            return False

        if not utils.moveFile(packagePathTmp, packagePath):
            return False
        if CraftCore.settings.get("CodeSigning", "MacAppleID", ""):
            if not __notarizeMacPackage(packagePath):
                return False
    return True


def __notarizeMacPackage(packagePath: Path):
    devID = CraftCore.settings.get("CodeSigning", "MacDeveloperId")
    appleID = CraftCore.settings.get("CodeSigning", "MacAppleID")
    teamId = re.search(r"\((.*)\)", devID).group(1)
    password = CraftChoicePrompt.promptForPassword(
        message=f"Enter the app password for {appleID}",
        key="MAC_APP_PASSWORD",
    )
    credentials = ["--apple-id", appleID, "--team-id", teamId, "--password", password]
    with io.StringIO() as out:
        submitted = utils.system(
            ["xcrun", "notarytool", "submit", packagePath, "--wait", "--output-format", "json"] + credentials,
            secret=[password],
            stdout=out,
        )
        output = out.getvalue()

    result = None
    for line in reversed(output.strip().splitlines()):
        try:
            result = json.loads(line)
            break
        except json.JSONDecodeError:
            continue
    if not isinstance(result, dict):
        CraftCore.log.error(f"Failed to parse the notarization result for {packagePath}: {utils.redact(output, [password])}")
        return False

    submissionId = result.get("id")
    status = result.get("status")
    CraftCore.log.info(f"Notarization of {packagePath.name}: status={status}, id={submissionId}, message={result.get('message')}")
    if submitted and status == "Accepted":
        return True

    CraftCore.log.error(f"Notarization of {packagePath} failed")
    if submissionId:
        utils.system(["xcrun", "notarytool", "log", submissionId] + credentials, secret=[password])
    return False


def signMacPackage(packagePath: str):
    if not CraftCore.settings.getboolean("CodeSigning", "Enabled", False):
        return utils.localSignMac([packagePath])

    with StageLogger("SignMacPackage", buffered=True, outputOnFailure=True):
        customComand = CraftCore.settings.get("CodeSigning", "MacCustomSignCommand", "")
        if customComand:
            CraftCore.log.info(f"Sign {packagePath} with custom command")
            cmd = shlex.split(customComand)
            cmd += [packagePath]
            return utils.system(cmd)
        else:
            # special case, two independent setups of craft might want to sign at the same time and only one keychain can be unlocked at a time
            with _MacSignScope() as scope:
                return __signMacPackage(Path(packagePath), scope)
