# SPDX-License-Identifier: BSD-2-Clause
# SPDX-FileCopyrightText: 2026 Hannah von Reth <vonreth@kde.org>

import configparser
import tempfile
import textwrap
from pathlib import Path
from unittest import mock

import CraftTestBase
from Blueprints import BlueprintYaml
from Blueprints.CraftPackageObject import BlueprintException, CraftPackageObject
from CraftCompiler import CraftCompilerSignature
from CraftCore import CraftCore
from options import UserOptions
from Utils.CraftHash import HashAlgorithm
from VersionInfo import VersionInfo


class TestBlueprintYaml(CraftTestBase.CraftTestBase):
    Pattern = """
        from Package.CMakePackageBase import CMakePackageBase


        class Pattern(CMakePackageBase):
            def __init__(self, **kwargs):
                super().__init__(**kwargs)
                self.subinfo.options.configure.args += ["-DPATTERN=ON"]
        """

    def setUp(self):
        super().setUp()
        self._oldSignature = CraftCore.compiler.signature
        self._setTarget("linux-gcc-x86_64")
        self.dir = tempfile.TemporaryDirectory()
        self.blueprintRoot = (Path(self.dir.name) / "blueprints").resolve()
        self.blueprintRoot.mkdir()
        patches = [
            mock.patch.object(CraftPackageObject, "_CraftPackageObject__rootPackage", None),
            mock.patch.object(CraftPackageObject, "_CraftPackageObject__rootDirectories", [self.blueprintRoot]),
            mock.patch.object(CraftPackageObject, "_allLeaves", {}),
            mock.patch.object(CraftPackageObject, "_recipes", {}),
            mock.patch.object(VersionInfo, "_VERSION_INFOS", {}),
            mock.patch.object(BlueprintYaml.VersionData, "_cache", {}),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        CraftCore.compiler.signature = self._oldSignature
        self.dir.cleanup()
        super().tearDown()

    def _setTarget(self, abi: str):
        CraftCore.compiler.signature = CraftCompilerSignature.parseAbi(abi, None)

    def _write(self, path: str, content: str):
        file = self.blueprintRoot / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(textwrap.dedent(content))

    def _blueprint(self, content: str, header: str = "schema: 1\ntype: cmake\n"):
        self._write("libs/foo/foo.yml", header + textwrap.dedent(content))

    def _load(self, name: str = "libs/foo"):
        return CraftPackageObject.get(name).instance

    def _assertFails(self, message: str, name: str = "libs/foo"):
        with self.assertRaises(BlueprintException) as context:
            self._load(name)
        self.assertIn(message, f"{context.exception}\n{context.exception.exception}")

    def test_declarative(self):
        self._blueprint("""
            displayName: Foo
            description: A foo
            webpage: https://example.com
            releaseManagerId: 42
            source:
              git: https://example.com/foo.git
              url: https://example.com/${PACKAGE_NAME}-${VERSION}.tar.gz
              srcDir: foo-${VERSION}
            versions:
              "1.10":
                digest: sha256:abc123
                patches: [a.diff, {file: b.diff, depth: 0}]
                patchLevel: 2
              "1.11": {digest: "sha512:def456", srcDir: other}
            default: "1.10"
            dependencies:
              runtime: [virtual/base, {name: libs/bar, version: "1.2"}]
              build: [dev-utils/cmake]
            """)
        package = self._load()
        subinfo = package.subinfo
        self.assertIn("CMakePackageBase", [x.__name__ for x in type(package).__mro__])
        self.assertEqual((subinfo.displayName, subinfo.description, subinfo.releaseManagerId), ("Foo", "A foo", 42))
        self.assertEqual(subinfo.targets, {"1.10": "https://example.com/foo-1.10.tar.gz", "1.11": "https://example.com/foo-1.11.tar.gz"})
        self.assertEqual(subinfo.targetInstSrc, {"1.10": "foo-1.10", "1.11": "other"})
        self.assertEqual(subinfo.targetDigests, {"1.10": (["abc123"], HashAlgorithm.SHA256), "1.11": (["def456"], HashAlgorithm.SHA512)})
        self.assertEqual(subinfo.svnTargets, {"master": "https://example.com/foo.git"})
        self.assertEqual(subinfo.patchToApply, {"1.10": [("a.diff", 1), ("b.diff", 0)]})
        self.assertEqual(package.version, "1.10-2")
        self.assertEqual(subinfo.runtimeDependencies, {"virtual/base": None, "libs/bar": "1.2"})
        self.assertEqual(subinfo.buildDependencies, {"dev-utils/cmake": None})

    def test_yamlAndPython(self):
        self._write("libs/libs.py", self.Pattern)
        self._blueprint("description: A foo\n", header="schema: 1\n")
        self._write(
            "libs/foo/foo.py",
            """
            from Blueprints.CraftPackageObject import CraftPackageObject


            class Package(CraftPackageObject.get("libs").pattern):
                def answer(self):
                    return 42
            """,
        )
        package = self._load()
        self.assertEqual(package.answer(), 42)
        self.assertEqual(package.subinfo.description, "A foo")

    def test_yamlAndPythonErrors(self):
        self._write("libs/foo/foo.py", "class Package:\n    pass\n")
        self._blueprint("")
        self._assertFails("the type is defined by")

    def test_noHybrid(self):
        self._write("libs/foo/foo.py", "class subinfo:\n    pass\n\n\nclass Package:\n    pass\n")
        self._blueprint("", header="schema: 1\n")
        self._assertFails("must not define subinfo")

    def test_defaultType(self):
        self._write("libs/libs.py", self.Pattern)
        self._blueprint("buildOptions:\n  configure.args: [-DFOO=ON]\n", header="schema: 1\n")
        self.assertEqual(self._load().subinfo.options.configure.args.get(), ["-DPATTERN=ON", "-DFOO=ON"])

    def test_defaultTypeMissing(self):
        self._blueprint("", header="schema: 1\n")
        self._assertFails("no category provides a pattern")

    def test_patternType(self):
        self._write("kde/kde.py", self.Pattern)
        self._write("kde/bar/bar.yml", "schema: 1\n")
        self._blueprint("", header="schema: 1\ntype: pattern:kde\n")
        self.assertEqual(self._load().subinfo.options.configure.args.get(), ["-DPATTERN=ON"])

    def test_fileNames(self):
        self._write("libs/foo/foo.yaml", "schema: 1\n")
        with self.assertRaisesRegex(BlueprintException, "must be named foo.yml"):
            CraftPackageObject.root()

    def test_wrongName(self):
        self._write("libs/foo/bar.yml", "schema: 1\n")
        with self.assertRaisesRegex(BlueprintException, "Recipes must match"):
            CraftPackageObject.root()

    def test_validation(self):
        for content, message in {
            "unknown: 1": "unknown: unknown key",
            "description: 1": "description: expected a string",
            "source: {url: x}\nversions:\n  1.10: {}": "expected a string, got 1.1, quote it",
            "source: {url: x}\nversions: ['1.0', '1.0']": "1.0 is listed twice",
            "source: {url: x}\nversions: ['1.0']\ndefault: '2.0'": "2.0 is not one of the available versions 1.0",
            "source: {url: 'x-${FOO}'}\nversions: ['1.0']": "Unknown placeholder 'FOO'",
            "versions: ['1.0']": "No url defined",
            "source: {url: x}\nversions: {'1.0': {digest: abc}}": "expected <algorithm>:<digest>",
            "description: a\ndescription: b": "duplicate key 'description'",
            "platforms: [Foo]": "platforms: unknown value 'foo'",
            "dependencies: {runtime: [{name: a, when: {}}]}": "the condition is empty",
            "buildOptions: {configure.foo: true}": "configure.foo: unknown option",
            "buildOptions: {configure.args: foo}": "expected a list",
            "buildOptions: {package.disableBinaryCache: 'yes'}": "expected true or false",
            "buildOptions: {dynamic.args: [foo]}": "expected <group>.<option>",
            "base: libs/missing": "does not exist",
        }.items():
            with self.subTest(content):
                self._blueprint(content + "\n")
                CraftPackageObject._CraftPackageObject__rootPackage = None
                self._assertFails(message)

    def test_platforms(self):
        self._write("libs/info.ini", "[General]\nplatforms = Unix\n")
        self._blueprint("platforms: [~Android]\n")
        category = self._load().package.categoryInfo
        self.assertTrue(category.isActive)
        self._setTarget("android-clang-arm64")
        self.assertFalse(category.isActive)
        self._setTarget("windows-cl-msvc2022-x86_64")
        self.assertFalse(category.isActive)

    def test_conditions(self):
        self._write("libs/bar/bar.yml", "schema: 1\ntype: cmake\n")
        self._write("libs/off/off.yml", "schema: 1\ntype: cmake\nplatforms: [Windows]\n")
        self._blueprint("""
            dependencies:
              runtime:
                - {name: linux, when: {platforms: [Linux, MacOS]}}
                - {name: windows, when: {platforms: [Windows]}}
                - {name: notLinux, when: {platforms: [~Linux]}}
                - {name: and, when: {platforms: [Linux], compiler: [CL]}}
                - {name: or, when: [{platforms: [Windows]}, {compiler: [GCC]}]}
                - {name: active, when: {active: [libs/bar]}}
                - {name: inactive, when: {active: [libs/bar, libs/off]}}
                - {name: option, when: {options: {buildStatic: false}}}
            """)
        self.assertEqual(list(self._load().subinfo.runtimeDependencies), ["linux", "or", "active", "option"])

    Options = """
        options:
          tools:
            type: bool
            description: Build the tools
            default: {when: {platforms: [Linux]}}
          renderer:
            type: enum
            values: [auto, opengl]
            description: The renderer
            default: auto
          jobs:
            type: int
            description: The number of jobs
            default: 4
          suffix:
            type: string
            description: The library suffix
            default: ""
        optionDefaults:
          buildTests: false
        """

    def test_options(self):
        self._blueprint(textwrap.dedent(self.Options) + textwrap.dedent("""
            source: {url: x}
            versions: ["1.0"]
            default: "1.0"
            buildOptions:
              configure.args:
                - -DTOOLS=${option.tools:onoff}
                - -Dtests=${option.buildTests:truefalse}
                - ${option.tools:enable:tools}
                - -DR=${option.renderer}-${option.jobs}-${VERSION}
                - {args: [-DGL], when: {options: {renderer: opengl}}}
                - {args: [-DAUTO], when: {options: {renderer: auto}}}
              package.disableBinaryCache: true
            """))
        subinfo = self._load().subinfo
        self.assertEqual(subinfo.options.configure.args.get(), ["-DTOOLS=ON", "-Dtests=false", "--enable-tools", "-DR=auto-4-1.0", "-DAUTO"])
        self.assertTrue(subinfo.options.package.disableBinaryCache)
        self.assertEqual(subinfo.options.dynamic.suffix, "")
        self.assertEqual(UserOptions.instance().registeredOptions["libs/foo"]["tools"].description, "Build the tools")

    def test_optionUserValues(self):
        self._blueprint(self.Options)
        settings = configparser.ConfigParser()
        settings.optionxform = str
        settings["libs/foo"] = {"tools": "off", "renderer": "opengl", "jobs": "8", "buildTests": "True"}
        with open(CraftCore.settings.get("Blueprints", "Settings"), "wt") as f:
            settings.write(f)
        dynamic = self._load().subinfo.options.dynamic
        self.assertEqual((bool(dynamic.tools), dynamic.renderer, dynamic.jobs, bool(dynamic.buildTests)), (False, "opengl", 8, True))
        self.assertFalse(dynamic.setOption("tools", "ture"))
        self.assertFalse(dynamic.setOption("renderer", "vulkan"))
        self.assertTrue(dynamic.setOption("renderer", "auto"))
        UserOptions.setOptions(["libs/foo.jobs = many"])
        with self.assertRaisesRegex(BlueprintException, "expected a number.\nThe number of jobs"):
            dynamic.jobs

    def test_optionInvalidUserValue(self):
        self._blueprint(self.Options)
        Path(CraftCore.settings.get("Blueprints", "Settings")).write_text("[libs/foo]\ntools = ture\n")
        self._assertFails("tools=ture\n'ture' is not valid, expected True or False.\nBuild the tools")

    def test_optionErrors(self):
        for content, message in {
            "options: {a: {type: bool, default: true}}": "options.a: description is required",
            "options: {a: {description: x, default: true}}": "options.a: type is required",
            "options: {a: {type: bool, description: x}}": "options.a: default is required",
            "options: {a: {type: bool, description: ' ', default: true}}": "the description is empty",
            "options: {a: {type: list, description: x, default: []}}": "expected one of bool, string, int, enum",
            "options: {a: {type: bool, description: x, default: 'no'}}": "expected true, false or a when condition",
            "options: {a: {type: int, description: x, default: true}}": "expected a number",
            "options: {a: {type: enum, description: x, default: b}}": "values is required",
            "options: {a: {type: enum, values: [c], description: x, default: b}}": "expected one of c, got 'b'",
            "options: {buildTests: {type: bool, description: x, default: true}}": "use optionDefaults",
            "optionDefaults: {foo: true}": "unknown option foo",
            "optionDefaults: {buildTests: 'no'}": "expected true or false",
            "buildOptions: {configure.args: ['${option.foo}']}": "unknown option foo",
            "buildOptions: {configure.args: ['${option.buildType:onoff}']}": "requires a bool option",
            "buildOptions: {configure.args: ['${option.buildTests:foo}']}": "invalid placeholder",
            "dependencies: {runtime: [{name: a, when: {options: {buildTests: 'no'}}}]}": "expected true or false",
        }.items():
            with self.subTest(content):
                self._blueprint(content + "\n")
                CraftPackageObject._CraftPackageObject__rootPackage = None
                UserOptions.UserOptionsSingleton._instance = None
                self._assertFails(message)

    def _writeBase(self):
        self._write(
            "kde/version.yml",
            """
            schema: 1
            source:
              url: https://example.com/${VERSION_MAJOR}/${PACKAGE_NAME}-${VERSION}.tar.xz
              digestUrl: https://example.com/${PACKAGE_NAME}-${VERSION}.sha256
              git: https://example.com/kde/${PACKAGE_NAME}.git
              gitMovedFrom: https://old.example.com/${PACKAGE_NAME}
              branches: [master, stable]
              tags: [v1]
            versions: ["1.0.0", "2.0.0"]
            default: "2.0.0"
            """,
        )

    def test_base(self):
        self._writeBase()
        self._write("kde/pim/version.yml", "schema: 1\nbase: kde\nsource: {git: 'https://example.com/pim/${PACKAGE_NAME}.git'}\n")
        self._blueprint("""
            base: kde/pim
            overrides:
              "*": {patches: [all.diff]}
              "1.0.0": {patches: [old.diff], patchLevel: 3}
              "0.9.0": {patches: [gone.diff]}
            """)
        with self.assertLogs(CraftCore.log, "WARNING") as logs:
            subinfo = self._load().subinfo
        self.assertIn("overrides.0.9.0", "\n".join(logs.output))
        self.assertEqual(subinfo.targets, {"1.0.0": "https://example.com/1/foo-1.0.0.tar.xz", "2.0.0": "https://example.com/2/foo-2.0.0.tar.xz"})
        self.assertEqual(
            subinfo.svnTargets,
            {
                "master": "https://example.com/pim/foo.git|master|",
                "stable": "https://example.com/pim/foo.git|stable|",
                "v1": "https://example.com/pim/foo.git||v1",
            },
        )
        self.assertEqual(subinfo.targetUpdatedRepoUrl["master"], ("https://old.example.com/foo", "https://example.com/pim/foo.git"))
        self.assertEqual(subinfo.buildTarget, "2.0.0")
        self.assertEqual(subinfo.patchToApply["1.0.0"], [("old.diff", 1)])
        self.assertEqual(subinfo.patchToApply["master"], [("all.diff", 1)])
        self.assertNotIn("0.9.0", subinfo.patchToApply)
        self.assertEqual(subinfo.patchLevel, {"1.0.0": 3})

    def test_baseVersionGroups(self):
        self._write(
            "qt/version.yml",
            """
            schema: 1
            source: {srcDir: "${PACKAGE_NAME}-${VERSION}"}
            versionGroups:
              - {url: "https://mirror/${VERSION}", versions: ["1.0"]}
              - {url: "https://upstream/${VERSION}", versions: ["2.0"]}
            """,
        )
        self._blueprint('base: qt\nsource: {packageName: bar}\nversions: {"3.0": {url: https://own/3.0}}\n')
        subinfo = self._load().subinfo
        self.assertEqual(subinfo.targets, {"1.0": "https://mirror/1.0", "2.0": "https://upstream/2.0", "3.0": "https://own/3.0"})
        self.assertEqual(subinfo.targetInstSrc["1.0"], "bar-1.0")

    def test_baseLoop(self):
        self._write("a/version.yml", "schema: 1\nbase: b\n")
        self._write("b/version.yml", "schema: 1\nbase: a\n")
        self._blueprint("base: a\n")
        self._assertFails("contains a loop")

    def test_baseVersionsOnly(self):
        self._write("kde/version.yml", "schema: 1\ntype: cmake\n")
        self._blueprint("base: kde\n")
        self._assertFails("type: unknown key")

    def test_legacyBlueprint(self):
        self._writeBase()
        self._write(
            "kde/bar/bar.py",
            """
            import info
            from Package.CMakePackageBase import CMakePackageBase


            class subinfo(info.infoclass):
                def setTargets(self):
                    self.versionInfo.setDefaultValues(gitUrl="https://example.com/other/${PACKAGE_NAME}.git", packageName="baz")
                    self.available = self.versionInfo.tarballs()


            class Package(CMakePackageBase):
                pass
            """,
        )
        subinfo = self._load("kde/bar").subinfo
        self.assertEqual(subinfo.available, ["1.0.0", "2.0.0"])
        self.assertEqual(subinfo.targets["1.0.0"], "https://example.com/1/baz-1.0.0.tar.xz")
        self.assertEqual(subinfo.svnTargets["master"], "https://example.com/other/baz.git|master|")
        self.assertEqual(subinfo.buildTarget, "2.0.0")

    def test_versionFileConflict(self):
        self._writeBase()
        self._write("kde/version.ini", "[General]\n")
        with self.assertRaisesRegex(BlueprintYaml.BlueprintYamlException, "remove one of them"):
            VersionInfo.findVersionFile(self.blueprintRoot / "kde")
