"""Code-signing notes must never reach the public repository.

A sibling project kept its signing notes private with a per-file exclusion list.
The next notes file in the same folder was not on the list and was public for
four days, with the Organization ID the CI holds as a secret. The sync script
therefore excludes the whole family by name prefix, and this test holds it there.
"""
from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SYNC = ROOT / "tools" / "prepare-public-repo.py"


def _sync_module():
    spec = importlib.util.spec_from_file_location("prepare_public_repo", SYNC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _repo_files() -> list[Path]:
    out = []
    for cmd in (["git", "ls-files"],
                ["git", "ls-files", "--others", "--exclude-standard"]):
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=30)
        assert r.returncode == 0, r.stderr
        out += [Path(line) for line in r.stdout.splitlines() if line]
    return out


def test_every_spelling_and_location_is_excluded():
    skip = _sync_module().should_skip
    for name in ("SIGNPATH-APPLICATION.md", "SIGNPATH-REPLY.md", "signpath-notes.txt",
                 "SignPath-Console.md", "docs/SIGNPATH-x.md", "packaging/wix/SIGNPATH-y.md"):
        assert skip(Path(name)), f"{name} would be published"


def test_ordinary_files_are_still_published():
    # A prefix rule that swallowed everything would pass the test above.
    skip = _sync_module().should_skip
    for name in ("README.md", "docs/code-signing.md", "packaging/build-msi.ps1"):
        assert skip(Path(name)) is None, f"{name} is excluded by mistake"


def test_the_notes_exist_and_none_slip_through():
    # Proves the scan covers something: if the notes are renamed or moved out of
    # the family, this goes red instead of becoming an empty loop.
    skip = _sync_module().should_skip
    notes = [p for p in _repo_files() if "signpath" in p.name.lower()]
    leaked = [str(p) for p in notes if not skip(p)]
    assert not leaked, f"signing notes that would be published: {leaked}"
    if not (ROOT / "CLAUDE.md").exists():
        # The public repository: the sync leaves out CLAUDE.md as it leaves out
        # the notes, so the notes are absent there by design and that is the
        # tree CI runs on. The existence check belongs to the working repo.
        pytest.skip("public tree: the signing notes are excluded from it by design")
    assert any(p.name == "SIGNPATH-APPLICATION.md" for p in notes), \
        "SIGNPATH-APPLICATION.md not found; keep signing notes named SIGNPATH-*"
