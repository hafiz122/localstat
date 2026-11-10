"""Exercise packaging validation with a copied bundle, without rebuilding it."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PackagingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="localstat package test ")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        for name in ("scripts/package-alpha.sh", "VERSION", "vendor/opensas/UPSTREAM_COMMIT"):
            destination = self.root / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, destination)
        shutil.copytree(ROOT / "licenses", self.root / "licenses")
        self.app = self.root / "dist/LocalStat.app"
        shutil.copytree(ROOT / "dist/LocalStat.app", self.app, symlinks=True)
        self.run_command("git", "init", "--quiet")
        self.run_command("git", "-c", "user.name=Packaging Test", "-c",
                         "user.email=packaging@example.invalid", "-c", "commit.gpgsign=false",
                         "commit", "--quiet", "--allow-empty", "-m", "Packaging fixture")
        self.plist = self.app / "Contents/Info.plist"
        self.metadata = plistlib.loads(self.plist.read_bytes())
        self.metadata["LocalStatSourceCommit"] = self.run_command("git", "rev-parse", "HEAD").stdout.strip()

    def run_command(self, *arguments):
        return subprocess.run(arguments, cwd=self.root, text=True, capture_output=True,
                              check=True, timeout=30)

    def package(self, environment=None):
        self.plist.write_bytes(plistlib.dumps(self.metadata))
        self.run_command("codesign", "--force", "--sign", "-", str(self.app))
        return subprocess.run(["/bin/bash", "scripts/package-alpha.sh"], cwd=self.root,
                              env=dict(os.environ, LOCALSTAT_USE_TESTED_APP="1", **(environment or {})),
                              capture_output=True, text=True, timeout=30)

    def test_accepts_matching_bundle(self):
        result = self.package()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Packaged ", result.stdout)

    def test_rejects_different_helper_release(self):
        version = "999.0.0-alpha"
        (self.root / "VERSION").write_text(version + "\n")
        self.metadata["LocalStatReleaseVersion"] = version
        self.metadata["CFBundleShortVersionString"] = "999.0.0"
        result = self.package()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Packaged ", result.stdout)

    def test_rejects_different_runtime_pin(self):
        (self.root / "vendor/opensas/UPSTREAM_COMMIT").write_text("0" * 40 + "\n")
        result = self.package()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Packaged ", result.stdout)

    def test_rejects_non_arm64_executables(self):
        commands = self.root / "commands"
        commands.mkdir()
        inspector = commands / "file"
        for executable in ("MacOS/LocalStat", "Helpers/opensas"):
            with self.subTest(executable=executable):
                inspector.write_text('#!/bin/sh\ncase "$1" in\n'
                                     f'  */Contents/{executable}) echo "Mach-O 64-bit executable x86_64" ;;\n'
                                     '  *) exec /usr/bin/file "$@" ;;\nesac\n')
                inspector.chmod(0o755)
                result = self.package({"PATH": str(commands) + os.pathsep + os.environ["PATH"]})
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("Packaged ", result.stdout)


if __name__ == "__main__":
    unittest.main()
