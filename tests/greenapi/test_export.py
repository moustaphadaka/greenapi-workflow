"""Public export (P03-T02, FR-031, NFR-006, D5).

A deny-listed path or string fails the export, a missing allow-listed path
fails it, a planted fake secret blocks it, the dry run lists exactly the
allow-listed files, and a push without --confirm (or without the licence
reading, the recorded digest or the pinned scanner) is refused. Pushes go to
a local bare repository.
"""

from __future__ import annotations

import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

import yaml

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "export-public.py"
IDENTITY = {
    "GIT_AUTHOR_NAME": "Export Test",
    "GIT_AUTHOR_EMAIL": "export-test@example.invalid",
    "GIT_COMMITTER_NAME": "Export Test",
    "GIT_COMMITTER_EMAIL": "export-test@example.invalid",
}


def _load_exporter():
    spec = importlib.util.spec_from_file_location("export_public", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


exporter = _load_exporter()

MANIFEST = {
    "schema": "greenapi.publish/v1",
    "include": ["greenapi/", "pyproject.toml", "tool.sh", "templates/ci/greenapi-*.yml"],
    "place": [
        {"from": "publish/github/workflows/", "to": ".github/workflows/"},
        {"from": "publish/README.md", "to": "README.md"},
    ],
    "exclude": ["**/*.pyc", "greenapi/internal_test.py"],
    "deny": {
        "paths": ["reports/", "docs/cfp/", "**/PROMISES-COVERAGE*"],
        "strings": ["dev.azure.com/axafrance", "intraxa"],
    },
    "scanner": {"lock": "lock.json", "entry": "secrets_scanner"},
    "licence": {"confirmed": False, "reading": None, "approved_by": None, "date": None},
    "branches": [],
}
FILES = {
    "greenapi/__init__.py": "VERSION = '1.0.0'\n",
    "greenapi/core.py": "def run():\n    return 0\n",
    "greenapi/internal_test.py": "# excluded\n",
    "greenapi/cache.pyc": "binary",
    "pyproject.toml": "[project]\nname = 'greenapi'\n",
    "tool.sh": "#!/bin/sh\nexec python -m greenapi \"$@\"\n",
    "templates/ci/greenapi-journeys.yml": "name: journeys\n",
    "templates/ci/other.yml": "name: other\n",
    "publish/github/workflows/tests.yml": "name: tests\n",
    "publish/README.md": "# greenapi\n",
    "docs/cfp/proposal.md": "internal\n",
    "reports/internal-api.json": "{}\n",
    "lock.json": '{"images": {"secrets_scanner": {"image": "zricethezav/gitleaks", "tag": "v8.30.1", '
    '"digest": "sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f"}}}\n',
}
EXPECTED = [
    ".github/workflows/tests.yml",
    "README.md",
    "greenapi/__init__.py",
    "greenapi/core.py",
    "pyproject.toml",
    "templates/ci/greenapi-journeys.yml",
    "tool.sh",
]


def _git(root: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(root), "-c", "init.defaultBranch=main", "-c", "user.name=Export Test",
         "-c", "user.email=export-test@example.invalid", *args],
        capture_output=True, text=True, check=True,
    )
    return completed.stdout.strip()


class _Repository:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir()
        _git(root, "init", "-q")
        for path, text in FILES.items():
            self.write(path, text)
        (root / "tool.sh").chmod(0o755)
        self.write_manifest(MANIFEST)
        self.commit("internal history that must never be published")

    def write(self, path: str, text: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def write_manifest(self, manifest: dict) -> None:
        self.write("publish/manifest.yaml", yaml.safe_dump(manifest, sort_keys=False))

    def commit(self, message: str = "change") -> str:
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", message)
        return _git(self.root, "rev-parse", "HEAD")

    def export(self, *options: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        code = exporter.main(["--root", str(self.root), *options], stdout=out, stderr=err)
        return code, out.getvalue(), err.getvalue()


def _listed(out: str) -> list[str]:
    return [line for line in out.splitlines() if line and " files from " not in line and not line.startswith("tree written")]


class ExportTests(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp(prefix="greenapi-export-test-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.folder = folder
        self.repo = _Repository(folder / "internal")
        patcher = mock.patch.dict(os.environ, IDENTITY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_dry_run_lists_exactly_the_allow_listed_files(self):
        code, out, err = self.repo.export()
        self.assertEqual(code, 0, err)
        self.assertEqual(_listed(out), EXPECTED)
        self.assertRegex(out, r"7 files from [0-9a-f]{12}, digest [0-9a-f]{64}")
        digest = out.split("digest ")[1].strip()
        with self.subTest("the committed state, not the working tree"):
            self.repo.write("greenapi/core.py", "def run():\n    return 1\n")
            self.repo.write("greenapi/untracked.py", "x = 1\n")
            code, out, _ = self.repo.export()
            self.assertEqual(code, 0)
            self.assertEqual(_listed(out), EXPECTED)
            self.assertIn(digest, out)
        with self.subTest("--out writes the same tree with its modes"):
            target = self.folder / "public"
            code, out, err = self.repo.export("--out", str(target))
            self.assertEqual(code, 0, err)
            written = sorted(path.relative_to(target).as_posix() for path in target.rglob("*") if path.is_file())
            self.assertEqual(written, EXPECTED)
            if os.name != "nt":
                self.assertTrue(os.access(target / "tool.sh", os.X_OK))
                self.assertFalse(os.access(target / "pyproject.toml", os.X_OK))
            code, _, err = self.repo.export("--out", str(target))
            self.assertEqual(code, 2)
            self.assertIn("must be a new or empty folder", err)

    def test_deny_listed_path_or_string_fails_the_export(self):
        cases = {
            "an included internal folder": (
                lambda: self.repo.write_manifest({**MANIFEST, "include": MANIFEST["include"] + ["reports/"]}),
                "reports/internal-api.json: deny-listed path (reports/)",
            ),
            "a copy of an internal page": (
                lambda: self.repo.write("greenapi/docs/PROMISES-COVERAGE.md", "matrix\n"),
                "greenapi/docs/PROMISES-COVERAGE.md: deny-listed path (**/PROMISES-COVERAGE*)",
            ),
            "an internal host": (
                lambda: self.repo.write("greenapi/core.py", "def run():\n    return 0\nURL = 'https://DEV.azure.com/AXAFRANCE/x'\n"),
                "greenapi/core.py:3: deny-listed string 'dev.azure.com/axafrance'",
            ),
            "an export-only file": (
                lambda: self.repo.write("publish/README.md", "# greenapi\n\nSee https://wiki.intraxa/x\n"),
                "README.md:3: deny-listed string 'intraxa'",
            ),
        }
        base = _git(self.repo.root, "rev-parse", "HEAD")
        for label, (change, message) in cases.items():
            with self.subTest(label):
                _git(self.repo.root, "reset", "-q", "--hard", base)
                change()
                self.repo.commit(label)
                code, _, err = self.repo.export()
                self.assertEqual(code, 1, err)
                self.assertIn(message, err)
                self.assertIn("export refused", err)

    def test_missing_allow_listed_path_fails_the_export(self):
        self.repo.write_manifest({**MANIFEST, "include": MANIFEST["include"] + ["lab/"]})
        self.repo.commit()
        code, _, err = self.repo.export()
        self.assertEqual(code, 2)
        self.assertIn("allow-listed path lab/ is missing from HEAD", err)
        with self.subTest("an export-only file"):
            _git(self.repo.root, "rm", "-q", "publish/README.md")
            self.repo.write_manifest(MANIFEST)
            self.repo.commit()
            code, _, err = self.repo.export()
            self.assertEqual(code, 2)
            self.assertIn("export-only path publish/README.md is missing", err)
        with self.subTest("two sources for one public path"):
            self.repo.write("publish/README.md", "# greenapi\n")
            self.repo.write("README.md", "# internal readme\n")
            self.repo.write_manifest({**MANIFEST, "include": MANIFEST["include"] + ["README.md"]})
            self.repo.commit()
            code, _, err = self.repo.export()
            self.assertEqual(code, 2)
            self.assertIn("README.md: both README.md and publish/README.md would land here", err)

    def test_planted_fake_secret_blocks_the_export(self):
        fake_key = "AKIA" + "Q7" * 8  # an access-key shape, assembled so no scanner flags this file
        self.repo.write("greenapi/settings.py", f"KEY = '{fake_key}'\n")
        self.repo.commit()
        code, _, err = self.repo.export()
        self.assertEqual(code, 1)
        self.assertIn("greenapi/settings.py:1: looks like a secret (AWS access key)", err)
        self.assertNotIn(fake_key, err)

    def test_push_without_confirm_is_refused(self):
        remote = self.folder / "public.git"
        _git(self.folder, "init", "-q", "--bare", str(remote))
        code, out, err = self.repo.export("--push", str(remote))
        self.assertEqual(code, 3)
        self.assertIn("push refused without --confirm", err)
        self.assertEqual(out, "")
        self.assertEqual(_git(remote, "for-each-ref"), "")

    @unittest.skipIf(os.name == "nt", "the fake gitleaks is a POSIX script")
    def test_push_gates_then_one_commit_per_release(self):
        remote = self.folder / "public.git"
        _git(self.folder, "init", "-q", "--bare", str(remote))
        record = self.folder / "changes.md"
        record.write_text("# changes\n", encoding="utf-8")
        bin_dir = self.folder / "bin"
        bin_dir.mkdir()
        scanner = bin_dir / "gitleaks"

        def fake_gitleaks(version: str, exit_code: int) -> None:
            scanner.write_text(
                f"#!{sys.executable}\nimport sys\n"
                f"if sys.argv[1:2] == ['version']:\n    print({version!r})\n    sys.exit(0)\n"
                f"print('finding: REDACTED') if {exit_code} == 1 else None\nsys.exit({exit_code})\n",
                encoding="utf-8",
            )
            scanner.chmod(0o755)

        push = ("--push", str(remote), "--confirm", "--record", str(record), "--scanner", "binary", "--tag", "v1.0.0")
        path = os.environ["PATH"]

        def run(options=push, environment_path: str = f"{bin_dir}{os.pathsep}{path}") -> tuple[int, str, str]:
            with mock.patch.dict(os.environ, {"PATH": environment_path}):
                return self.repo.export(*options)

        with self.subTest("licence gate"):
            code, _, err = run()
            self.assertEqual(code, 3)
            self.assertIn("licence gate", err)
        licensed = {**MANIFEST, "licence": {"confirmed": True, "reading": "test reading", "approved_by": "tester", "date": "2027-01-15"}}
        self.repo.write_manifest(licensed)
        self.repo.commit("licence confirmed")
        _, dry_run, _ = self.repo.export()
        digest = dry_run.split("digest ")[1].strip()
        with self.subTest("digest not recorded"):
            code, _, err = run()
            self.assertEqual(code, 3)
            self.assertIn(f"the dry-run digest {digest} is not approved in", err)
        with self.subTest("a digest without who and when approves nothing"):
            record.write_text(f"# changes\n\n| dry run | 3 files, digest `{digest}` |\n"
                              f"Approved export digest {digest}\n", encoding="utf-8")
            code, _, err = run()
            self.assertEqual(code, 3)
            self.assertIn(f"Approved export digest {digest} by <who> on <YYYY-MM-DD>", err)
        record.write_text(f"# changes\n\n* Approved export digest `{digest}` by tester on 2027-01-15\n", encoding="utf-8")
        with self.subTest("scanner missing"):
            code, _, err = run(environment_path=str(Path(shutil.which("git")).parent))
            self.assertEqual(code, 3)
            self.assertIn("gitleaks is not on PATH", err)
        with self.subTest("scanner not the pinned version"):
            fake_gitleaks("8.21.0", 0)
            code, _, err = run()
            self.assertEqual(code, 3)
            self.assertIn("is not the pinned v8.30.1", err)
        with self.subTest("the scanner's finding blocks the push"):
            fake_gitleaks("8.30.1", 1)
            code, _, err = run()
            self.assertEqual(code, 1)
            self.assertIn("the secrets scanner found leaks", err)
        self.assertEqual(_git(remote, "for-each-ref"), "", "nothing may be pushed before every gate passes")

        fake_gitleaks("8.30.1", 0)
        internal_head = _git(self.repo.root, "rev-parse", "HEAD")
        code, out, err = run()
        self.assertEqual(code, 0, err)
        self.assertIn("main: pushed", out)
        self.assertIn("main: tagged v1.0.0", out)
        first = _git(remote, "rev-parse", "refs/heads/main")
        self.assertEqual(_git(remote, "rev-parse", "refs/tags/v1.0.0"), first)
        self.assertEqual(_git(remote, "rev-list", "--count", first), "1", "one commit, no internal history")
        self.assertNotEqual(first, internal_head)
        missing = subprocess.run(["git", "-C", str(remote), "cat-file", "-e", internal_head], capture_output=True)
        self.assertNotEqual(missing.returncode, 0, "the internal commit must not reach the public repository")
        self.assertEqual(sorted(_git(remote, "ls-tree", "-r", "--name-only", first).splitlines()), EXPECTED)
        self.assertIn("100755 blob", _git(remote, "ls-tree", first, "tool.sh"))
        self.assertEqual(_git(remote, "log", "-1", "--format=%s", first), "greenapi v1.0.0")

        with self.subTest("the next release is one more commit on top, with its branches"):
            self.repo.write("greenapi/core.py", "def run():\n    return 2\n")
            _git(self.repo.root, "branch", "lab-step-1")
            self.repo.write_manifest({**licensed, "branches": [{"name": "lab/step-1", "ref": "lab-step-1"}]})
            self.repo.commit("second release")
            out_text = io.StringIO()
            exporter.main(["--root", str(self.repo.root)], stdout=out_text, stderr=io.StringIO())
            main_digest = out_text.getvalue().split("digest ")[1].strip()
            branch_selection = exporter.select(self.repo.root, yaml.safe_load((self.repo.root / "publish/manifest.yaml").read_text()), "lab-step-1")
            record.write_text("".join(f"Approved export digest {value} by tester on 2027-03-15\n"
                                      for value in (digest, main_digest, branch_selection.digest())), encoding="utf-8")
            code, out, err = run(push[:-1] + ("v1.1.0",))
            self.assertEqual(code, 0, err)
            second = _git(remote, "rev-parse", "refs/heads/main")
            self.assertEqual(_git(remote, "rev-parse", f"{second}^"), first)
            self.assertEqual(_git(remote, "rev-list", "--count", second), "2")
            self.assertIn("return 2", _git(remote, "show", f"{second}:greenapi/core.py"))
            lab = _git(remote, "rev-parse", "refs/heads/lab/step-1")
            self.assertIn("return 0", _git(remote, "show", f"{lab}:greenapi/core.py"))
            self.assertEqual(_git(remote, "rev-list", "--count", lab), "1")


class ApprovalTests(unittest.TestCase):
    def test_only_lines_naming_who_and_when_approve(self):
        digest = "ab" * 32
        self.assertEqual(exporter.approved_digests(f"Approved export digest {digest} by A. Reviewer on 2027-01-15"), {digest})
        self.assertEqual(exporter.approved_digests(f"* approved export digest: `{digest}` by tester on 2027-01-15."), {digest})
        for text in (f"digest {digest}", f"Approved export digest {digest}", f"Approved export digest {digest} by tester",
                     f"Not approved: export digest {digest} by tester on 2027-01-15", f"Approved export digest {digest[:-1]} by x on 2027-01-15"):
            with self.subTest(text=text):
                self.assertEqual(exporter.approved_digests(text), set())


class GlobTests(unittest.TestCase):
    def test_folder_segment_and_double_star_patterns(self):
        cases = [
            ("greenapi/", "greenapi/a/b.py", True),
            ("greenapi/", "greenapi", False),
            ("greenapi/", "greenapi-extra/a.py", False),
            ("templates/ci/greenapi-*.yml", "templates/ci/greenapi-journeys.yml", True),
            ("templates/ci/greenapi-*.yml", "templates/ci/sub/greenapi-x.yml", False),
            ("**/PROMISES-COVERAGE*", "PROMISES-COVERAGE.md", True),
            ("**/PROMISES-COVERAGE*", "docs/french/PROMISES-COVERAGE.md", True),
            ("**/__pycache__/**", "greenapi/__pycache__/x.pyc", True),
            ("Axa Summit Workshop CFP.md", "Axa Summit Workshop CFP.md", True),
            ("devoxx-*.md", "docs/devoxx-x.md", False),
        ]
        for pattern, path, expected in cases:
            with self.subTest(pattern=pattern, path=path):
                self.assertEqual(bool(exporter.glob_pattern(pattern).match(path)), expected)


class CommittedManifestTests(unittest.TestCase):
    """The real manifest against this repository's tracked and new files."""

    def test_manifest_exports_the_tool_and_nothing_internal(self):
        listing = subprocess.run(
            ["git", "-C", str(REPO), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            capture_output=True, check=True,
        ).stdout.decode().split("\0")
        with tempfile.TemporaryDirectory(prefix="greenapi-export-real-") as folder:
            copy = Path(folder) / "repo"
            for name in filter(None, listing):
                source = REPO / name
                if not source.is_file():
                    continue
                target = copy / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
            _git(copy, "init", "-q")
            _git(copy, "add", "-A")
            _git(copy, "commit", "-q", "-m", "snapshot")
            out, err = io.StringIO(), io.StringIO()
            code = exporter.main(["--root", str(copy)], stdout=out, stderr=err)
        self.assertEqual(code, 0, err.getvalue())
        files = set(_listed(out.getvalue()))
        for expected in (
            ".github/workflows/greenapi-tests.yml", "README.md", "NOTICE.md", "greenapi/cli.py",
            "greenapi.sh", "setup.py", "samples/journey-demo/greenapi.yaml", "templates/ci/greenapi-journeys.yml",
            "templates/adr/0011-journey-budget.md", "scripts/green-api-auto-discover.py", "dashboard/index.save.html",
            "docs/greenapi/README.md", "docs/international/greenapi/README.md", "tests/greenapi/test_cli.py",
        ):
            self.assertIn(expected, files)
        for internal in (
            "devoxx-france-2027.md", "devoxx-green-journey-tool-plan.md", "docs/devoxx/promises.yaml",
            "scripts/export-public.py", "scripts/check-devoxx-promises.py", "publish/manifest.yaml",
            "tests/greenapi/test_export.py", "tests/greenapi/test_promises.py", "index.html", ".github/workflows/pages.yml",
        ):
            self.assertNotIn(internal, files)
        self.assertFalse([name for name in files if name.startswith("publish/")])


if __name__ == "__main__":
    unittest.main()
