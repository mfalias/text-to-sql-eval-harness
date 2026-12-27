"""The check that guards the mini_dev clone: scripts/check_mini_dev.sh.

`scripts/check_parity.py` imports BIRD's official scorer from a git clone, so
that clone has to be at the pinned commit and unchanged. These tests run the
check on throwaway git repos in a tmp dir. They never touch the real clone, the
network or the user's git config.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_mini_dev.sh"


@pytest.fixture
def env(tmp_path):
    """A clean environment, so no git setting or global ignore file leaks in."""
    home = tmp_path / "home"
    home.mkdir()
    return {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_NAME": "test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }


def _git(env, repo, *args):
    done = subprocess.run(
        ["git", "-C", str(repo), *args], env=env, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


def _commit_all(env, repo):
    _git(env, repo, "add", "-A")
    _git(env, repo, "commit", "-q", "-m", "test")
    return _git(env, repo, "rev-parse", "HEAD")


@pytest.fixture
def clone(tmp_path, env):
    repo = tmp_path / "mini_dev"
    (repo / "evaluation").mkdir(parents=True)
    (repo / "evaluation" / "evaluation_ex.py").write_text("OFFICIAL = 1\n")
    (repo / ".gitignore").write_text("ignored.py\n")
    _git(env, repo, "init", "-q")
    _commit_all(env, repo)
    return repo


@pytest.fixture
def pin(tmp_path, env, clone):
    """A pin file holding the clone's commit, so each test adds one fault only."""
    path = tmp_path / "mini_dev.commit"
    path.write_text(_git(env, clone, "rev-parse", "HEAD") + "\n")
    return path


def _check(env, clone, pin):
    return subprocess.run(
        ["bash", str(SCRIPT), str(clone), str(pin)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _assert_refused(result, message):
    # The message matters: a missing or broken script also exits nonzero.
    assert result.returncode == 1
    assert message in result.stderr


def test_matching_clone_passes(env, clone, pin):
    assert _check(env, clone, pin).returncode == 0


def test_pycache_in_evaluation_passes(env, clone, pin):
    """Python writes these itself when the official scorer is imported."""
    cache = clone / "evaluation" / "__pycache__"
    cache.mkdir()
    (cache / "evaluation_ex.cpython-313.pyc").write_bytes(b"compiled")
    assert _check(env, clone, pin).returncode == 0


def test_wrong_commit_is_refused(env, clone, pin):
    pinned = pin.read_text().strip()
    (clone / "evaluation" / "evaluation_ex.py").write_text("OFFICIAL = 2\n")
    actual = _commit_all(env, clone)
    _assert_refused(_check(env, clone, pin), f"is at {actual}, expected {pinned}")


def test_edited_tracked_file_is_refused(env, clone, pin):
    (clone / "evaluation" / "evaluation_ex.py").write_text("OFFICIAL = 'edited'\n")
    _assert_refused(_check(env, clone, pin), "has edited tracked files")


def test_missing_clone_is_refused(env, tmp_path, pin):
    _assert_refused(_check(env, tmp_path / "nowhere", pin), "clone not found")


def test_folder_inside_another_repo_is_refused(env, clone, pin):
    """Git looks upwards for a repo, so it would answer with the outer one's
    commit. The pin matches that commit here, so comparing commits is not enough."""
    inner = clone / "data" / "mini_dev"
    (inner / "evaluation").mkdir(parents=True)
    _assert_refused(_check(env, inner, pin), "is not its own git repo")


def test_untracked_file_in_evaluation_is_refused(env, clone, pin):
    """That folder comes first on the import path, so a stray file there can
    replace a real module."""
    (clone / "evaluation" / "func_timeout.py").write_text("PLANTED = 1\n")
    _assert_refused(_check(env, clone, pin), "has untracked files in evaluation/")


def test_ignored_file_in_evaluation_is_refused(env, clone, pin):
    """git status hides ignored files, but Python would still import them."""
    (clone / "evaluation" / "ignored.py").write_text("PLANTED = 1\n")
    _assert_refused(_check(env, clone, pin), "has untracked files in evaluation/")
