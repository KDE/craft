# -*- coding: utf-8 -*-
# SPDX-License-Identifier: BSD-2-Clause
# SPDX-FileCopyrightText: 2026 Hannah von Reth <vonreth@kde.org>

from pathlib import Path

import utils
from CraftBase import InitGuard
from Packager.PackagerBase import PackagerBase
from Utils import CodeSign, CraftHash


class IPAPackager(PackagerBase):
    @InitGuard.init_once
    def __init__(self, **kwargs):
        super().__init__(**kwargs)

    def setDefaults(self, defines: dict[str, str]) -> dict[str, str]:
        defines = super().setDefaults(defines)
        defines["setupname"] = f"{defines['setupname']}.ipa"
        return defines

    def createPackage(self):
        defines = self.setDefaults(self.defines)
        appPath = self.getMacAppPath(defines, lookupPath=self.imageDir())
        if not appPath:
            return False

        archive = Path(self.archiveDir())
        utils.cleanDirectory(archive)
        payload = archive / "Payload"
        bundle = payload / appPath.name
        if not utils.copyDir(appPath, bundle, linkOnly=False):
            return False
        if not CodeSign.signIOSApp(bundle):
            return False

        ipa = Path(defines["setupname"])
        if ipa.exists():
            utils.deleteFile(ipa)
        utils.createDir(ipa.parent)
        if not utils.system(["ditto", "-c", "-k", "--norsrc", "--noextattr", "--noqtn", "--keepParent", payload, ipa]):
            return False
        CraftHash.createDigestFiles(ipa)
        return True
