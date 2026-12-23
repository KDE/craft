import re

import utils
from Blueprints.CraftPackageObject import CraftPackageObject
from Blueprints.CraftVersion import CraftVersion
from Blueprints.MetaInfo import MetaInfo
from CraftCore import CraftCore
from options import UserOptions
from Utils import CraftTimer

try:
    from rich.columns import Columns
    from rich.panel import Panel
    from rich.progress import track
    from rich.style import Style
    from rich.table import Table
    from rich.text import Text
except ImportError:
    track = None


class SeachPackage(object):
    def __init__(self, package):
        self.path = package.path
        self.name = package.name

        info = MetaInfo(package)
        self.displayName = info.displayName
        self.webpage = info.webpage
        self.description = info.description
        self.tags = info.tags

        versions = info.versions
        versions.sort(key=lambda x: CraftVersion(x))
        self.availableVersions = ", ".join(versions)

    @property
    def package(self):
        # we can't cache the whole instance
        out = CraftPackageObject.get(self.path)
        if not out:
            CraftCore.log.error("Cache corrupted")
            CraftCore.cache.clear()
            exit(1)
        return out

    def _installed(self):
        # init package so that dynamic options are loaded etc
        self.package.instance
        installed = CraftCore.installdb.getInstalledPackages(self.package)
        if not installed:
            return None, None
        if len(installed) > 1:
            raise Exception("Multiple installs are not supported")
        return installed[0].getVersion() or None, installed[0].getRevision() or None

    def __rich__(self):
        version, revision = self._installed()
        package = self.package
        categoryInfo = package.categoryInfo

        def value(v, style=""):
            return Text(str(v), style=style) if v else Text("-", style="dim")

        def supported(matches, details):
            return Text.assemble(("yes", "green") if matches else ("no", "bold red"), (f" ({details})", "dim"))

        options = UserOptions.get(package)
        registered = UserOptions.instance().registeredOptions[package.path]
        optionTexts = []
        for key in sorted(registered):
            current = getattr(options, key)
            if current is None:
                optionTexts.append(Text.assemble((key, "cyan"), (f"={registered[key]}", "dim")))
            else:
                optionTexts.append(Text.assemble((key, "cyan"), "=", str(current)))

        descriptions = [Text.assemble((key, "cyan"), ": ", option.description) for key, option in sorted(registered.items()) if option.description]

        buildTarget = None if package.isCategory() else package.subinfo.buildTarget
        versions = Text(", ").join(Text(v, style="bold green" if v == buildTarget else "") for v in self.availableVersions.split(", ") if v)

        grid = Table.grid(padding=(0, 2))
        grid.add_column(style="bold", no_wrap=True)
        grid.add_column(overflow="fold")
        grid.add_row("Name", value(self.displayName, "bold"))
        grid.add_row("Description", value(self.description))
        grid.add_row("Homepage", value(self.webpage, Style(color="blue", underline=True, link=self.webpage) if self.webpage else ""))
        grid.add_row("Blueprint", value(package.source or package.filePath, "dim"))
        grid.add_row("Tags", value(self.tags))
        grid.add_row()
        grid.add_row("Platform", supported(categoryInfo.platforms.matches(CraftCore.compiler.platform), categoryInfo.platforms))
        grid.add_row("Compiler", supported(categoryInfo.compiler.matches(CraftCore.compiler.compiler), categoryInfo.compiler))
        grid.add_row("Architecture", supported(categoryInfo.architecture.matches(CraftCore.compiler.architecture), categoryInfo.architecture))
        grid.add_row()
        grid.add_row("Latest version", value(package.version, "bold"))
        grid.add_row("Installed", Text(version, style="green") if version else Text("not installed", style="dim"))
        if revision:
            grid.add_row("Revision", Text(revision))
        grid.add_row("Available", versions or value(None))
        grid.add_row()
        grid.add_row("Options", Columns(optionTexts, padding=(0, 2)))
        if descriptions:
            grid.add_row("", Text("\n").join(descriptions))
        return Panel(grid, title=Text(package.path, style="bold cyan"), title_align="left", border_style="blue")

    def __str__(self):
        return f"""\
{self.package}
    Name: {self.displayName}
    BlueprintPath: {self.package.source or self.package.filePath}
"""


def packages():
    if not CraftCore.cache.availablePackages:
        CraftCore.cache.availablePackages = []
        CraftCore.log.info("Updating search cache:")
        packages = CraftPackageObject.root().allChildren()
        console = utils.richConsole()
        if console:
            packages = track(packages, description="Blueprints", console=console, transient=True)
        for p in packages:
            CraftCore.cache.availablePackages.append(SeachPackage(p))
    return CraftCore.cache.availablePackages


def printSearch(search_package, maxDist=2):
    searchPackageLower = search_package.lower()
    isPath = "/" in searchPackageLower
    with CraftTimer.Timer("Search", 0):
        similar = []
        match = None
        package_re = re.compile(f".*{search_package}.*", re.IGNORECASE)
        for searchPackage in packages():
            packageString = searchPackage.path if isPath else searchPackage.name
            levDist = abs(len(searchPackageLower) - len(packageString))
            if levDist <= maxDist:
                levDist = utils.levenshtein(searchPackageLower, packageString.lower())
            if levDist == 0:
                match = (levDist, searchPackage)
                break
            elif package_re.match(searchPackage.path):
                similar.append((levDist - maxDist, searchPackage))
            elif len(packageString) > maxDist and levDist <= maxDist:
                similar.append((levDist, searchPackage))
            else:
                if package_re.match(searchPackage.description) or package_re.match(searchPackage.tags):
                    similar.append((100, searchPackage))

        if match is None:
            if len(similar) > 0:
                CraftCore.log.info(f"Craft was unable to find {search_package}, similar packages are:")
                similar.sort(key=lambda x: x[0])
            else:
                CraftCore.log.info(f"Craft was unable to find {search_package}")
        else:
            CraftCore.log.info(f"Package {search_package} found:")
            similar = [match]

        console = utils.richConsole()
        for levDist, searchPackage in similar:
            CraftCore.log.debug((vars(searchPackage), levDist))
            if console:
                console.print(searchPackage)
            else:
                CraftCore.log.info(searchPackage)
