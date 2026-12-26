"""No file the public mirror receives names a workstation's own paths (train D-2, D1R-DEBT-2).

The D1 review (2026-11-28) found the answer corpus carrying the capturing machine's pytest path and
user name, and three older comments with a home path or a scratch folder. The corpus has its own
pin (``contract/test_route_answers_file.py``); this one reads every tracked file the mirror ships,
the shipped set derived from ``sync-to-clean.yml`` itself (``source_tree.stripped_by_mirror``), so
a path the sync strips (``0xcc/``, ``AGENT.md``) may name the workstation and a shipped one may not.

What counts as a workstation path, each generic (this file ships too, so it names no one):

- a home folder, ``/home/<name>`` or ``/Users/<name>``, other than the placeholder names tests use;
- the memory-folder form of one, ``-home-<name>-app-``;
- a session scratch folder, ``/tmp/claude-<uid>``;
- a pytest temporary root, ``pytest-of-<name>``;
- and the name of the user running the test, as a word, when it is not a placeholder: on the
  workstation that is the name itself, wherever it is written.
"""

from __future__ import annotations

import getpass
import re
import subprocess

import pytest

from tests.support.source_tree import REPO, stripped_by_mirror

#: Names tests use for a made-up user, and CI's own. Never a real person's.
PLACEHOLDERS = frozenset({"someone", "secret", "runner", "user", "u", "me", "test", "root"})

PATTERNS = {
    "home folder": re.compile(r"/(?:home|Users)/([A-Za-z0-9_][\w.-]*)"),
    "memory-folder form": re.compile(r"-home-([A-Za-z0-9_][\w.-]*?)-app-"),
    "session scratch folder": re.compile(r"/tmp/claude-(\d+)"),
    "pytest temporary root": re.compile(r"pytest-of-([A-Za-z0-9_][\w.-]*)"),
}


def hits(text: str, user: str | None) -> list[tuple[str, str]]:
    """(kind, match) for each workstation path in ``text``."""
    found = [
        (kind, m.group(0))
        for kind, pattern in PATTERNS.items()
        for m in pattern.finditer(text)
        if m.group(1) not in PLACEHOLDERS
    ]
    if user and user not in PLACEHOLDERS and len(user) >= 4:
        found += [
            ("user name", m.group(0))
            for m in re.finditer(rf"(?<![\w-]){re.escape(user)}(?![\w-])", text)
        ]
    return found


def _user() -> str | None:
    try:
        return getpass.getuser()
    except (KeyError, OSError):  # no passwd entry in some containers
        return None


def shipped() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True)
    return [
        rel
        for rel in (raw.decode() for raw in out.stdout.split(b"\0") if raw)
        if not stripped_by_mirror(rel) and (REPO / rel).is_file()
    ]


def test_no_shipped_file_names_a_workstation_path() -> None:
    user = _user()
    leaks: list[str] = []
    scanned = 0
    for rel in shipped():
        # Binary files too (parquet fixtures, images): a path written into one ships like any
        # other. The forms searched for are ASCII, so undecodable bytes are replaced, never a skip
        # (train D-2 review: a skip let a planted path in a parquet fixture through, control R-W7).
        text = (REPO / rel).read_bytes().decode("utf-8", errors="replace")
        scanned += 1
        for number, line in enumerate(text.splitlines(), 1):
            leaks += [f"{rel}:{number}: {kind} {match!r}" for kind, match in hits(line, user)]
    assert scanned > 1000, f"only {scanned} shipped text files read: the shipped set is wrong"
    assert not leaks, "the public mirror would receive workstation paths:\n" + "\n".join(leaks)


#: The examples are composed at run time: written out, this file (which the scan reads too) would
#: be a hit of its own.
NAME, UID = "alice", "1000"


@pytest.mark.parametrize(
    "line",
    [
        f"checked with ls /home/{NAME}/app/miForge",
        f"see /Users/{NAME}/notes",
        f"memory -home-{NAME}-app-miStudio-miDataworks",
        "memory -home-" + "a-b-c" + "-app-miStudio",
        f"record in /tmp/claude-{UID}/e2e/RECORD.md",
        f"disk_path /tmp/pytest-of-{NAME}/pytest-7/test_x0/data",
    ],
)
def test_each_form_is_a_hit(line: str) -> None:
    assert hits(line, None), line


@pytest.mark.parametrize(
    "line",
    [
        'ValueError("/home/secret/path leaked")',
        "the log in /home/someone/app",
        "/home/runner/work/miDataworks",
        r"re.compile(r'^/.*?/pytest-of-[^/]+/pytest-\d+/')",
        "the capture had written /tmp/pytest-of-<user>/",
        "a home directory, /home/, is never read",
    ],
)
def test_placeholders_and_patterns_are_not(line: str) -> None:
    assert hits(line, None) == [], line


def test_the_running_users_name_is_a_hit_as_a_word() -> None:
    assert hits("signed off by alice-b on the box", "alice-b") == [("user name", "alice-b")]
    assert hits("malice-bound", "alice-b") == []
    assert hits("runner here", "runner") == []  # a placeholder is never searched for
