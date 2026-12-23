# SPDX-License-Identifier: BSD-2-Clause
# SPDX-FileCopyrightText: 2026 Hannah von Reth <vonreth@kde.org>

import importlib
import re
from pathlib import Path
from types import SimpleNamespace
from typing import NoReturn

import info
from Blueprints import BlueprintYaml
from Blueprints.CraftPackageObject import BlueprintException, CraftPackageObject
from CraftCore import CraftCore
from options import UserOptions
from Utils.Arguments import Arguments
from Utils.CraftBool import CraftBool


class YamlInfo(info.infoclass):
    """A subinfo which is defined by a yml file"""

    PlaceholderPattern = re.compile(r"\$\{option\.([^}:]*)(?::([^}:]*))?(?::([^}]*))?\}")

    def __init__(self, parent, path: Path, data: dict):
        self._path = path
        self._yaml = data
        super().__init__(parent)

    def _fail(self, key: str, message: str) -> NoReturn:
        raise BlueprintYaml.BlueprintYamlException(self._path, key, message)

    def _registeredOption(self, name: str, key: str):
        registered = UserOptions.instance().registeredOptions[self.parent.package.path]
        if name not in registered:
            self._fail(key, f"unknown option {name}")
        return registered[name]

    def _filter(self, name: str, values: list[str], key: str):
        flagType = {"platforms": CraftCore.compiler.Platforms, "compiler": CraftCore.compiler.Compiler, "architecture": CraftCore.compiler.Architecture}[name]
        try:
            return CraftCore.compiler.CompilerFilter.parse(flagType, values)
        except KeyError as e:
            self._fail(key, f"unknown value {e}")

    def _matches(self, condition, key: str) -> bool:
        if isinstance(condition, list):
            return any([self._matches(x, f"{key}[{i}]") for i, x in enumerate(condition)])
        current = {"platforms": CraftCore.compiler.platform, "compiler": CraftCore.compiler.compiler, "architecture": CraftCore.compiler.architecture}
        results = []
        for name, value in condition.items():
            path = f"{key}.{name}"
            if name in current:
                results.append(self._filter(name, value, path).matches(current[name]))
            elif name == "active":
                for package in value:
                    if not CraftPackageObject.get(package):
                        self._fail(path, f"unknown package {package}")
                    results.append(self.options.isActive(package))
            else:
                for option, expected in value.items():
                    self._checkOptionValue(option, expected, f"{path}.{option}")
                    results.append(getattr(self.options.dynamic, option) == expected)
        return all(results)

    def _checkOptionValue(self, name: str, value, key: str):
        option = self._registeredOption(name, key)
        if option.typeName == "enum" and value not in option.values:
            self._fail(key, f"expected {option.expected}, got {value!r}")
        default = option.value
        if isinstance(default, (bool, CraftBool)):
            valid = isinstance(value, bool)
            expected = "true or false"
        elif default is int or isinstance(default, int):
            valid = isinstance(value, int) and not isinstance(value, bool)
            expected = "a number"
        else:
            valid = isinstance(value, str)
            expected = "a string"
        if not valid:
            self._fail(key, f"expected {expected}, got {value!r}")

    def _boolValue(self, value, key: str) -> bool:
        return self._matches(value["when"], f"{key}.when") if isinstance(value, dict) else value

    def registerOptions(self):
        for name, option in self._yaml.get("options", {}).items():
            key = f"options.{name}"
            if name in UserOptions.instance().registeredOptions[self.parent.package.path]:
                self._fail(key, "the option is already registered, use optionDefaults to change the default of a built-in option")
            default = option["default"]
            if option["type"] == "bool":
                default = bool(self._boolValue(default, f"{key}.default"))
            self.options.dynamic.registerOption(
                name,
                default,
                compatible=option.get("compatible", False),
                typeName=option["type"],
                description=option["description"],
                values=option.get("values"),
            )
        for name, default in self._yaml.get("optionDefaults", {}).items():
            key = f"optionDefaults.{name}"
            if name in self._yaml.get("options", {}):
                self._fail(key, "the option is defined in options")
            if isinstance(default, dict):
                BlueprintYaml._Checker(self._path).boolOrCondition(default, key)
                default = bool(self._boolValue(default, key))
            self._checkOptionValue(name, default, key)
            self.options.dynamic.setDefault(name, default)

    def setTargets(self):
        for name in ("displayName", "description", "webpage", "tags", "releaseManagerId"):
            if name in self._yaml:
                setattr(self, name, self._yaml[name])
        for name in BlueprintYaml.FILTER_KEYS:
            if name in self._yaml:
                categoryInfo = self.parent.package.categoryInfo
                setattr(categoryInfo, name, getattr(categoryInfo, name) & self._filter(name, self._yaml[name], name))

        versionData = BlueprintYaml.VersionData.fromData(self._path, self._yaml, self.parent.package.blueprintRoot)
        self.versionInfo.setTargetsFromYaml(versionData)
        available = [*self.targets, *self.svnTargets]
        if versionData.default and versionData.default not in available:
            self._fail("default", f"{versionData.default} is not one of the available versions {', '.join(available)}")

        for ver, entry in versionData.versions.items():
            self._setPatches([ver], entry["own"])
        overrides = self._yaml.get("overrides", {})
        self._setPatches(available, overrides.get("*", {}))
        for ver, entry in overrides.items():
            if ver == "*":
                continue
            if ver not in available:
                CraftCore.log.warning(f"{self._path}: overrides.{ver}: the version does not exist, the override is ignored")
                continue
            self._setPatches([ver], entry)

    def _setPatches(self, versions: list[str], entry: dict):
        for ver in versions:
            if "patches" in entry:
                self.patchToApply[ver] = [(x["file"], x.get("depth", 1)) if isinstance(x, dict) else (x, 1) for x in entry["patches"]]
            if "patchLevel" in entry:
                self.patchLevel[ver] = entry["patchLevel"]

    def setDependencies(self):
        targets = {"runtime": self.runtimeDependencies, "build": self.buildDependencies, "packaging": self.packagingDependencies}
        for kind, entries in self._yaml.get("dependencies", {}).items():
            for i, entry in enumerate(entries):
                if isinstance(entry, str):
                    entry = {"name": entry}
                if "when" not in entry or self._matches(entry["when"], f"dependencies.{kind}[{i}].when"):
                    targets[kind][entry["name"]] = entry.get("version")

    def _expand(self, text: str, key: str) -> str:
        def expandOption(match: re.Match) -> str:
            name, modifier, argument = match.groups()
            option = self._registeredOption(name, key)
            value = getattr(self.options.dynamic, name)
            if modifier is None:
                return str(value)
            if not isinstance(option.value, (bool, CraftBool)):
                self._fail(key, f":{modifier} requires a bool option, {name} is none")
            value = CraftBool(value)
            if modifier == "onoff" and argument is None:
                return value.asOnOff
            if modifier == "truefalse" and argument is None:
                return str(value).lower()
            if modifier == "enable" and argument:
                return f"--{value.asEnableDisable}-{argument}"
            self._fail(key, f"invalid placeholder {match.group(0)}")

        text = self.PlaceholderPattern.sub(expandOption, text)
        try:
            return self.versionInfo.format(text, self.buildTarget or "")
        except KeyError as e:
            self._fail(key, f"unknown placeholder {e}")

    def applyBuildOptions(self):
        for name, value in self._yaml.get("buildOptions", {}).items():
            key = f"buildOptions.{name}"
            groupName, optionName = name.split(".")
            group = getattr(self.options, groupName)
            if not hasattr(group, optionName):
                self._fail(key, "unknown option")
            current = getattr(group, optionName)
            if isinstance(value, list):
                if current is not None and not isinstance(current, (Arguments, list)):
                    self._fail(key, "the option does not accept a list")
                args = []
                for i, entry in enumerate(value):
                    path = f"{key}[{i}]"
                    if isinstance(entry, str):
                        entry = {"args": [entry]}
                    if "when" not in entry or self._matches(entry["when"], f"{path}.when"):
                        args += [self._expand(x, path) for x in entry["args"]]
                setattr(group, optionName, (Arguments() if current is None else current) + args)
            else:
                if isinstance(current, (Arguments, list)):
                    self._fail(key, "expected a list")
                if isinstance(current, (bool, CraftBool)) != isinstance(value, bool) and current is not None:
                    self._fail(key, f"expected {'true or false' if isinstance(current, (bool, CraftBool)) else type(current).__name__}, got {value!r}")
                setattr(group, optionName, self._expand(value, key) if isinstance(value, str) else value)


def _packageType(package: CraftPackageObject, path: Path, data: dict) -> type:
    name = data.get("type")
    if name is None:
        category = package.parent
        while category and category.path != "/":
            if category.source and category.isCategory():
                category.instance
                if category._pattern:
                    return category._pattern
            category = category.parent
        raise BlueprintYaml.BlueprintYamlException(path, "type", "type is required, no category provides a pattern")
    if name.startswith(BlueprintYaml.PATTERN_PREFIX):
        category = CraftPackageObject.get(name[len(BlueprintYaml.PATTERN_PREFIX) :])
        if not category:
            raise BlueprintYaml.BlueprintYamlException(path, "type", f"unknown category in {name}")
        return category.pattern
    module, className = BlueprintYaml.PACKAGE_TYPES[name]
    return getattr(importlib.import_module(module), className)


def createModule(package: CraftPackageObject, path: Path, pythonModule=None):
    """
    Provides the subinfo, and without a python module also the Package, for a yml blueprint
    """
    path = Path(path)
    data = BlueprintYaml.load(path)
    if pythonModule:
        if hasattr(pythonModule, "subinfo"):
            raise BlueprintException(f"{package.source} must not define subinfo, it is defined by {path}", package)
        if not hasattr(pythonModule, "Package"):
            raise BlueprintException(f"{package.source} must define Package", package)
        if "type" in data:
            raise BlueprintYaml.BlueprintYamlException(path, "type", f"the type is defined by {package.source}")
        packageClass = pythonModule.Package
    else:
        packageClass = type("Package", (_packageType(package, path, data),), {"__module__": path.stem})
    return SimpleNamespace(Package=packageClass, subinfo=lambda parent: YamlInfo(parent, path, data))
