# -*- coding: utf-8 -*-
# Copyright 2018 Hannah von Reth <vonreth@kde.org>
# Copyright 2018 Łukasz Wojniłowicz <lukasz.wojnilowicz@gmail.com>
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

import info
from CraftCore import CraftCore
from Package.CMakePackageBase import CMakePackageBase
from Utils import CraftHash


class subinfo(info.infoclass):
    def registerOptions(self):
        self.parent.package.categoryInfo.platforms &= ~CraftCore.compiler.Platforms.iOS

    def setTargets(self):
        self.description = "a library providing a self-contained, serverless, zero-configuration, transactional SQL database engine"
        self.webpage = "https://sqlite.org"
        self.releaseManagerId = 4877

        self.targets["3.39.2"] = "https://sqlite.org/2022/sqlite-amalgamation-3390200.zip"
        self.targetInstSrc["3.39.2"] = "sqlite-amalgamation-3390200"
        self.targetDigests["3.39.2"] = (["87775784f8b22d0d0f1d7811870d39feaa7896319c7c20b849a4181c5a50609b"], CraftHash.HashAlgorithm.SHA256)
        self.patchToApply["3.39.2"] = [("sqlite-3.26.0-20181216.diff", 1), ("sqlite-3.31.1-20201026.diff", 1), ("sqlite-3.39.2-20220728.diff", 1)]

        self.targets["3.42.0"] = "https://sqlite.org/2023/sqlite-amalgamation-3420000.zip"
        self.targetInstSrc["3.42.0"] = "sqlite-amalgamation-3420000"
        self.targetDigests["3.42.0"] = (["1cc824d0f5e675829fa37018318fda833ea56f7e9de2b41eddd9f7643b5ec29e"], CraftHash.HashAlgorithm.SHA256)
        self.patchToApply["3.42.0"] = [(".3.42", 1)]

        self.targets["3.46.0"] = "https://sqlite.org/2024/sqlite-amalgamation-3460000.zip"
        self.targetInstSrc["3.46.0"] = "sqlite-amalgamation-3420000"
        self.targetDigests["3.46.0"] = (["1221eed70de626871912bfca144c00411f0c30d3c2b7935cff3963b63370ef7c"], CraftHash.HashAlgorithm.SHA256)
        self.patchToApply["3.46.0"] = [(".3.42", 1)]

        self.targets["3.50.2"] = "https://sqlite.org/2025/sqlite-amalgamation-3500200.zip"
        self.targetInstSrc["3.50.2"] = "sqlite-amalgamation-3500200"
        self.targetDigests["3.50.2"] = (["387991de2834b5da2894119ff4173a9ea0779ea55ebcf53d9a40b24d1dc2484e"], CraftHash.HashAlgorithm.SHA256)
        self.patchToApply["3.50.2"] = [(".3.50", 1)]

        self.targets["3.50.4"] = "https://sqlite.org/2025/sqlite-amalgamation-3500400.zip"
        self.targetInstSrc["3.50.4"] = "sqlite-amalgamation-3500400"
        self.targetDigests["3.50.4"] = (["1d3049dd0f830a025a53105fc79fd2ab9431aea99e137809d064d8ee8356b032"], CraftHash.HashAlgorithm.SHA256)
        self.patchToApply["3.50.4"] = [(".3.50", 1)]

        self.targets["3.53.2"] = "https://sqlite.org/2026/sqlite-amalgamation-3530200.zip"
        self.targetInstSrc["3.53.2"] = "sqlite-amalgamation-3530200"
        self.targetDigests["3.53.2"] = (["8a310d0a16c7a90cacd4c884e70faa51c902afed2a89f63aaa0126ab83558a32"], CraftHash.HashAlgorithm.SHA256)
        self.patchToApply["3.53.2"] = [(".3.50", 1)]

        self.targets["3.54.1"] = "https://sqlite.org/2026/sqlite-amalgamation-3540100.zip"
        self.targetInstSrc["3.54.1"] = "sqlite-amalgamation-3540100"
        self.targetDigests["3.54.1"] = (["0a9c8e34352dad46006aa82836d5383bff9dc6bc9ce5a60553c05aa30e6ad1f9"], CraftHash.HashAlgorithm.SHA256)
        self.patchToApply["3.54.1"] = [(".3.50", 1)]

        self.defaultTarget = "3.54.1"

    def setDependencies(self):
        self.runtimeDependencies["virtual/base"] = None


class Package(CMakePackageBase):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
