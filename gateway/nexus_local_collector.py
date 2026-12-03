"""KERNEL+ local Git HEAD collector (stdlib only, read-only, ZERO_SPEND).

Optional local repository source adapter. It never scans drives, fetches remotes,
updates repository refs, dispatches work, or treats a source revision as a QA
or permission receipt. A caller must explicitly configure the owned repo path.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

COMMIT = re.compile(r"^[0-9a-f]{40}$")
ALIAS = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_. +\-]{0,98}$")


class SourceUnavailable(RuntimeError):
    """Safely redacted and non-authoritative local source failure."""


def read_local_head(repo_path: Path, alias: str = "owner-controlled repo", timeout: float = 8.0) -> dict:
    """Return only directly supported source metadata from a known local Git repo.

    A 40-character hash identifies a source object, not independent signing,
    a GitHub-main claim, an exclusive writer lease, or permission to act.
    """
    if not ALIAS.fullmatch(alias) or any(part in alias.lower() for part in ("bearer ", "password", "secret", "token", "api_key")):
        raise ValueError("Repository display alias is invalid")
    if not (1 <= timeout <= 30):
        raise ValueError("Source command timeout must be within 1-30 seconds")
    path = Path(repo_path).expanduser().resolve()
    if not path.is_dir():
        raise SourceUnavailable("Configured repository path unavailable")
    binary = shutil.which("git")
    if not binary:
        raise SourceUnavailable("Local Git binary unavailable")
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_NO_LAZY_FETCH"] = "1"

    def git(*args: str, optional: bool = False) -> str | None:
        try:
            response = subprocess.run(
                [binary, "-C", str(path), *args], capture_output=True, text=True,
                check=False, timeout=timeout, env=env, stdin=subprocess.DEVNULL
            )
        except (OSError, subprocess.TimeoutExpired) as err:
            raise SourceUnavailable("Local Git read failed or timed out") from None
        if response.returncode != 0:
            if optional:
                return None
            raise SourceUnavailable("Configured path is not a readable Git source")
        value = response.stdout.strip()
        if not value or "\n" in value or len(value) > 256:
            raise SourceUnavailable("Unexpected Git metadata output")
        return value

    # Verify an actual repository and immutable object. Never fetch/pull here.
    if git("rev-parse", "--is-inside-work-tree") != "true":
        raise SourceUnavailable("Configured path is not a Git working tree")
    head = git("rev-parse", "--verify", "HEAD^{commit}")
    if not COMMIT.fullmatch(head or ""):
        raise SourceUnavailable("Invalid local commit SHA")
    branch = git("symbolic-ref", "--quiet", "--short", "HEAD", optional=True) or "detached"
    if len(branch) > 100 or any(ch in branch for ch in "\r\n\0"):
        raise SourceUnavailable("Unexpected branch name")
    committed_at = git("show", "-s", "--format=%cI", head)
    try:
        datetime.fromisoformat(committed_at.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        raise SourceUnavailable("Invalid commit timestamp") from None
    return {
        "schema": "kernel-local-source-observation/v1",
        "id": f"git-local-{head[:16]}",
        "repositoryAlias": alias,
        "head": head,
        "branch": branch,
        "commitDate": committed_at,
        "observedAt": datetime.now(timezone.utc).isoformat(),
        "method": "local-git-readonly",
        "scope": "configured-repository-only",
        "localSourceVerified": True,
        "sourceSignatureVerified": False,
        "currentRemoteMainVerified": False,
        "executionVerified": False,
        "dispatchAuthorized": False,
        "runner": "self-hosted",
        "zeroSpend": True,
        "sourcePathExposed": False,
    }
