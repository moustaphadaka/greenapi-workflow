"""Build hook: package the season-1 analyzer files with greenapi.

The endpoints stage runs the season-1 analyzer unchanged and the ADR
checker extends ``scripts/adr_rules.py``.  Those files live at the
repository root, so the build copies them into ``greenapi/_season1/``,
mirroring the repository layout, for installed (non-clone) use.  The
locator in ``greenapi/season1.py`` prefers the clone's own files.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

ROOT = Path(__file__).resolve().parent
SEASON1_FILES = (
    "scripts/green-api-auto-discover.py",
    "scripts/architecture_rules.py",
    "scripts/adr_rules.py",
    "scripts/generate-dashboard.py",
    "dashboard/index.save.html",
    ".spectral.yml",
    "green-score-threshold.json",
)


def _season1_sources() -> list[str]:
    files = list(SEASON1_FILES)
    files.extend(
        str(path.relative_to(ROOT)).replace("\\", "/")
        for path in sorted((ROOT / "templates" / "adr").glob("*.md"))
    )
    return files


class BuildPyWithSeason1(build_py):
    def run(self) -> None:
        super().run()
        target_root = Path(self.build_lib) / "greenapi" / "_season1"
        for relative in _season1_sources():
            source = ROOT / relative
            if not source.is_file():
                raise FileNotFoundError(f"Season-1 file missing from the source tree: {relative}")
            target = target_root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)


setup(cmdclass={"build_py": BuildPyWithSeason1})
