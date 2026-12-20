# SPDX-License-Identifier: BSD-2-Clause
# SPDX-FileCopyrightText: 2026 Hannah von Reth <vonreth@kde.org>
import info
from Package.PipPackageBase import PipPackageBase


class subinfo(info.infoclass):
    def setTargets(self):
        for ver in ["0.6.0"]:
            self.svnTargets[ver] = ""
        self.defaultTarget = "0.6.0"
        self.releaseManagerId = 393347
        self.description = "SBOMs for Python distributions: write PEP 770 CycloneDX SBOMs into wheels"

    def setDependencies(self):
        self.runtimeDependencies["virtual/base"] = None
        self.buildDependencies["python-modules/pip"] = None
        self.runtimeDependencies["libs/python"] = None
        self.buildDependencies["python-modules/hatch-vcs"] = None
        self.buildDependencies["python-modules/hatch-fancy-pypi-readme"] = None
        self.runtimeDependencies["python-modules/installer"] = None
        self.runtimeDependencies["python-modules/packageurl-python"] = None
        self.runtimeDependencies["python-modules/packaging"] = None
        self.runtimeDependencies["python-modules/zipremove"] = None
        self.runtimeDependencies["python-modules/hatchling"] = None


class Package(PipPackageBase):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
