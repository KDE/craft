# SPDX-License-Identifier: BSD-2-Clause
# SPDX-FileCopyrightText: 2026 Hannah von Reth <vonreth@kde.org>

import copy
import re
from pathlib import Path

import yaml

SCHEMA_VERSION = 1
VERSION_FILE = "version.yml"

PACKAGE_TYPES = {
    "autotools": ("Package.AutoToolsPackageBase", "AutoToolsPackageBase"),
    "binary": ("Package.BinaryPackageBase", "BinaryPackageBase"),
    "cmake": ("Package.CMakePackageBase", "CMakePackageBase"),
    "makefile": ("Package.MakeFilePackageBase", "MakeFilePackageBase"),
    "meson": ("Package.MesonPackageBase", "MesonPackageBase"),
    "msbuild": ("Package.MSBuildPackageBase", "MSBuildPackageBase"),
    "perl": ("Package.PerlPackageBase", "PerlPackageBase"),
    "pip": ("Package.PipPackageBase", "PipPackageBase"),
    "qmake": ("Package.QMakePackageBase", "QMakePackageBase"),
    "sourceonly": ("Package.SourceOnlyPackageBase", "SourceOnlyPackageBase"),
    "virtual": ("Package.VirtualPackageBase", "VirtualPackageBase"),
}
PATTERN_PREFIX = "pattern:"

OPTION_TYPES = {"bool": bool, "string": str, "int": int, "enum": str}
FILTER_KEYS = ("platforms", "compiler", "architecture")
BUILD_OPTION_GROUPS = ("fetch", "unpack", "configure", "make", "install", "qmerge", "package")

_URL_KEYS = {"url", "digestUrl", "srcDir", "configurePath", "installPath"}
_SOURCE_KEYS = _URL_KEYS | {"git", "gitMovedFrom", "branches", "tags", "packageName"}
_VERSION_KEYS = _URL_KEYS | {"digest", "patches", "patchLevel"}
_SHARED_KEYS = {"schema", "base", "source", "versions", "versionGroups", "default", "releaseManagerId"}
_BLUEPRINT_KEYS = _SHARED_KEYS | {
    "displayName",
    "description",
    "webpage",
    "tags",
    "type",
    *FILTER_KEYS,
    "options",
    "optionDefaults",
    "overrides",
    "dependencies",
    "buildOptions",
}


class BlueprintYamlException(Exception):
    def __init__(self, path, key: str, message: str):
        super().__init__(f"{path}: {key}: {message}" if key else f"{path}: {message}")


class _Loader(getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
    def construct_mapping(self, node, deep=False):
        seen = set()
        for keyNode, _ in node.value:
            key = self.construct_object(keyNode, deep=True)
            if key in seen:
                raise yaml.constructor.ConstructorError(None, None, f"duplicate key {key!r}", keyNode.start_mark)
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


class _Checker(object):
    def __init__(self, path: Path):
        self.path = path

    def fail(self, key: str, message: str):
        raise BlueprintYamlException(self.path, key, message)

    def type(self, value, types, key: str, expected: str):
        if not isinstance(value, types) or (isinstance(value, bool) and types is int):
            self.fail(key, f"expected {expected}, got {value!r}")

    def string(self, value, key: str):
        if not isinstance(value, str):
            hint = ", quote it" if isinstance(value, (bool, int, float)) or hasattr(value, "isoformat") else ""
            self.fail(key, f"expected a string, got {value!r}{hint}")

    def strings(self, value, key: str):
        self.type(value, list, key, "a list")
        for i, x in enumerate(value):
            self.string(x, f"{key}[{i}]")

    def mapping(self, value, allowed, key: str):
        self.type(value, dict, key, "a mapping")
        for k in value:
            path = f"{key}.{k}" if key else str(k)
            self.string(k, path)
            if allowed is not None and k not in allowed:
                self.fail(path, f"unknown key, expected one of {', '.join(sorted(allowed))}")

    def condition(self, value, key: str, nested: bool = False):
        if isinstance(value, list) and not nested:
            if not value:
                self.fail(key, "the list of conditions is empty")
            for i, x in enumerate(value):
                self.condition(x, f"{key}[{i}]", nested=True)
            return
        self.mapping(value, {*FILTER_KEYS, "options", "active"}, key)
        if not value:
            self.fail(key, "the condition is empty")
        for k in (*FILTER_KEYS, "active"):
            if k in value:
                self.strings(value[k], f"{key}.{k}")
        if "options" in value:
            self.mapping(value["options"], None, f"{key}.options")

    def source(self, value, key: str):
        self.mapping(value, _SOURCE_KEYS, key)
        for k, v in value.items():
            if k in {"branches", "tags"}:
                self.strings(v, f"{key}.{k}")
            elif k == "git" and isinstance(v, dict):
                self.mapping(v, None, f"{key}.git")
                for branch, url in v.items():
                    self.string(url, f"{key}.git.{branch}")
            else:
                self.string(v, f"{key}.{k}")

    def patches(self, value, key: str):
        self.type(value, list, key, "a list")
        for i, x in enumerate(value):
            path = f"{key}[{i}]"
            if isinstance(x, dict):
                self.mapping(x, {"file", "depth"}, path)
                self.string(x.get("file"), f"{path}.file")
                self.type(x.get("depth", 1), int, f"{path}.depth", "a number")
            else:
                self.string(x, path)

    def versionEntry(self, value, key: str, allowed=frozenset(_VERSION_KEYS)):
        self.mapping(value, allowed, key)
        for k, v in value.items():
            path = f"{key}.{k}"
            if k == "patches":
                self.patches(v, path)
            elif k == "patchLevel":
                self.type(v, int, path, "a number")
            elif k == "digest":
                self.string(v, path)
                if not re.fullmatch(r"(sha1|sha224|sha256|sha512|md5):[0-9a-f]+", v):
                    self.fail(path, f"expected <algorithm>:<digest>, got {v!r}")
            else:
                self.string(v, path)

    def versions(self, value, key: str):
        if isinstance(value, dict):
            self.mapping(value, None, key)
            for ver, entry in value.items():
                self.versionEntry({} if entry is None else entry, f"{key}.{ver}")
        else:
            self.strings(value, key)

    def options(self, value, key: str):
        self.mapping(value, None, key)
        for name, option in value.items():
            path = f"{key}.{name}"
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name):
                self.fail(path, "invalid option name")
            self.mapping(option, {"type", "description", "default", "values", "compatible"}, path)
            for required in ("type", "description", "default"):
                if required not in option:
                    self.fail(path, f"{required} is required")
            optionType = option["type"]
            if optionType not in OPTION_TYPES:
                self.fail(f"{path}.type", f"expected one of {', '.join(OPTION_TYPES)}, got {optionType!r}")
            self.string(option["description"], f"{path}.description")
            if not option["description"].strip():
                self.fail(f"{path}.description", "the description is empty")
            self.type(option.get("compatible", False), bool, f"{path}.compatible", "true or false")
            if (optionType == "enum") != ("values" in option):
                self.fail(path, "values is required for the type enum" if optionType == "enum" else "values is only valid for the type enum")
            default = option["default"]
            if optionType == "bool":
                self.boolOrCondition(default, f"{path}.default")
            elif optionType == "int":
                self.type(default, int, f"{path}.default", "a number")
            else:
                self.string(default, f"{path}.default")
            if optionType == "enum":
                self.strings(option["values"], f"{path}.values")
                if default not in option["values"]:
                    self.fail(f"{path}.default", f"expected one of {', '.join(option['values'])}, got {default!r}")

    def boolOrCondition(self, value, key: str):
        if isinstance(value, dict):
            self.mapping(value, {"when"}, key)
            self.condition(value.get("when"), f"{key}.when")
        else:
            self.type(value, bool, key, "true, false or a when condition")

    def dependencies(self, value, key: str):
        self.mapping(value, {"runtime", "build", "packaging"}, key)
        for kind, entries in value.items():
            path = f"{key}.{kind}"
            self.type(entries, list, path, "a list")
            for i, x in enumerate(entries):
                entryPath = f"{path}[{i}]"
                if not isinstance(x, dict):
                    self.string(x, entryPath)
                    continue
                self.mapping(x, {"name", "version", "when"}, entryPath)
                self.string(x.get("name"), f"{entryPath}.name")
                if "version" in x:
                    self.string(x["version"], f"{entryPath}.version")
                if "when" in x:
                    self.condition(x["when"], f"{entryPath}.when")

    def buildOptions(self, value, key: str):
        self.mapping(value, None, key)
        for name, v in value.items():
            path = f"{key}.{name}"
            if name.count(".") != 1 or name.split(".")[0] not in BUILD_OPTION_GROUPS:
                self.fail(path, f"expected <group>.<option> with one of the groups {', '.join(BUILD_OPTION_GROUPS)}")
            if isinstance(v, list):
                for i, x in enumerate(v):
                    if isinstance(x, dict):
                        self.mapping(x, {"args", "when"}, f"{path}[{i}]")
                        self.strings(x.get("args"), f"{path}[{i}].args")
                        self.condition(x.get("when"), f"{path}[{i}].when")
                    else:
                        self.string(x, f"{path}[{i}]")
            else:
                self.type(v, (bool, int, str), path, "a list, a string, a number, true or false")

    def shared(self, data: dict):
        if data.get("schema") != SCHEMA_VERSION:
            self.fail("schema", f"expected {SCHEMA_VERSION}, got {data.get('schema')!r}")
        for k in ("base", "default"):
            if k in data:
                self.string(data[k], k)
        if "releaseManagerId" in data:
            self.type(data["releaseManagerId"], int, "releaseManagerId", "a number")
        if "source" in data:
            self.source(data["source"], "source")
        if "versions" in data:
            self.versions(data["versions"], "versions")
        if "versionGroups" in data:
            self.type(data["versionGroups"], list, "versionGroups", "a list")
            for i, group in enumerate(data["versionGroups"]):
                path = f"versionGroups[{i}]"
                self.mapping(group, _URL_KEYS | {"versions"}, path)
                if "versions" not in group:
                    self.fail(path, "versions is required")
                self.versions(group["versions"], f"{path}.versions")
                self.source({k: v for k, v in group.items() if k != "versions"}, path)

    def blueprint(self, data: dict):
        for k in ("displayName", "description", "webpage", "tags", "type"):
            if k in data:
                self.string(data[k], k)
        packageType = data.get("type")
        if packageType is not None and not packageType.startswith(PATTERN_PREFIX) and packageType not in PACKAGE_TYPES:
            self.fail("type", f"expected {PATTERN_PREFIX}<category> or one of {', '.join(sorted(PACKAGE_TYPES))}, got {packageType!r}")
        for k in FILTER_KEYS:
            if k in data:
                self.strings(data[k], k)
        if "options" in data:
            self.options(data["options"], "options")
        if "optionDefaults" in data:
            self.mapping(data["optionDefaults"], None, "optionDefaults")
        if "overrides" in data:
            self.mapping(data["overrides"], None, "overrides")
            for ver, entry in data["overrides"].items():
                self.versionEntry(entry, f"overrides.{ver}", {"patches", "patchLevel"})
        if "dependencies" in data:
            self.dependencies(data["dependencies"], "dependencies")
        if "buildOptions" in data:
            self.buildOptions(data["buildOptions"], "buildOptions")


def load(path: Path, shared: bool = False) -> dict:
    path = Path(path)
    try:
        with path.open("rt", encoding="utf-8") as f:
            data = yaml.load(f, Loader=_Loader)
    except yaml.YAMLError as e:
        raise BlueprintYamlException(path, "", f"invalid YAML: {e}") from e
    checker = _Checker(path)
    checker.mapping(data, _SHARED_KEYS if shared else _BLUEPRINT_KEYS, "")
    checker.shared(data)
    if not shared:
        checker.blueprint(data)
    return data


class VersionData(object):
    """
    The version related part of a blueprint, merged with its chain of bases.
    Values of the file closest to the blueprint win.
    """

    _cache: dict[Path, "VersionData"] = {}

    def __init__(self):
        self.source = {}
        self.versions = {}
        self.default = None

    @staticmethod
    def fromFile(path: Path, blueprintRoot: Path, _chain: tuple = ()) -> "VersionData":
        path = Path(path).resolve()
        if path in _chain:
            raise BlueprintYamlException(path, "base", "the chain of bases contains a loop")
        if path not in VersionData._cache:
            VersionData._cache[path] = VersionData.fromData(path, load(path, shared=True), blueprintRoot, _chain + (path,))
        return copy.deepcopy(VersionData._cache[path])

    @staticmethod
    def fromData(path: Path, data: dict, blueprintRoot: Path, _chain: tuple = ()) -> "VersionData":
        out = VersionData()
        if "base" in data:
            basePath = Path(blueprintRoot) / data["base"] / VERSION_FILE
            if not basePath.exists():
                raise BlueprintYamlException(path, "base", f"{basePath} does not exist")
            out = VersionData.fromFile(basePath, blueprintRoot, _chain)
        out._merge(path, data)
        return out

    def overrideSource(self, source: dict):
        if isinstance(source.get("git"), dict):
            self.source.pop("branches", None)
        self.source.update(source)
        for entry in self.versions.values():
            for key in source:
                entry["group"].pop(key, None)

    def _merge(self, path: Path, data: dict):
        self.overrideSource(data.get("source", {}))
        groups = [{"versions": data.get("versions", {})}, *data.get("versionGroups", [])]
        added = set()
        for group in groups:
            versions = group["versions"]
            entries = versions if isinstance(versions, dict) else dict.fromkeys(versions)
            for ver, entry in entries.items():
                if ver in added or (not isinstance(versions, dict) and versions.count(ver) > 1):
                    raise BlueprintYamlException(path, "versions", f"{ver} is listed twice")
                added.add(ver)
                self.versions[ver] = {"group": {k: v for k, v in group.items() if k != "versions"}, "own": dict(entry or {})}
        self.default = data.get("default", self.default)

    @property
    def tarballs(self) -> list[str]:
        return list(self.versions)

    @property
    def branches(self) -> list[str]:
        if "branches" in self.source:
            return self.source["branches"]
        git = self.source.get("git")
        if isinstance(git, dict):
            return list(git)
        return ["master"] if git else []

    @property
    def tags(self) -> list[str]:
        return self.source.get("tags", [])
