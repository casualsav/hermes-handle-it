"""The comment check (checks/comments.py): this repo passes it, and it tells a bad comment from a useful one."""

import runpy
import subprocess
import sys
from pathlib import Path

import pytest

CHECK = Path(__file__).resolve().parent.parent / "checks" / "comments.py"
scan = runpy.run_path(str(CHECK))["scan"]


def kinds(source, name="x.py"):
    return [kind for _, kind, _ in scan(name, source)]


def test_this_repo_has_no_bad_comments():
    run = subprocess.run([sys.executable, str(CHECK)], capture_output=True, text=True)
    assert run.returncode == 0, f"fix what each comment covers for, never reword it to pass:\n{run.stdout}{run.stderr}"


@pytest.mark.parametrize("source, kind, name", [
    ("# load the prices\nprices = load_prices()\n", "restates", "x.py"),
    ("total = add(a, b)  # add the total\n", "restates", "x.py"),
    ("# ---- step one ----\nx = 1\n", "banner", "x.py"),
    ("# x = compute(3)\nx = 1\n", "dead code", "x.py"),
    ("# import os\nx = 1\n", "dead code", "x.py"),
    ("# this used to divide by 100\nx = 1\n", "history", "x.py"),
    ("# TODO handle gaps\nx = 1\n", "excuse", "x.py"),
    ('def f():\n    """Skips bad rows for now."""\n', "excuse", "x.py"),
    ("#!/bin/bash\n# temporary fix\nls\n", "excuse", "x.sh"),
    ("// TODO retry\nrun();\n", "excuse", "x.js"),
    ("# this was moved here\njobs:\n", "history", "x.yml")])
def test_a_bad_comment_is_caught(source, kind, name):
    assert kinds(source, name) == [kind]


@pytest.mark.parametrize("source", [
    "# stamps land a few ms late\nt = t.floor('h')\n",
    "from a import b  # noqa: E402\n",
    "# workaround for https://github.com/duckdb/duckdb/issues/1\nx = 1\n",
    "s = '# TODO not a comment'\n",
    "# the file is used to seed the average\nx = 1\n",
    "# the key used to sign requests\nx = 1\n",
    "# nothing left to read:\n# return early\nx = 1\n",
    "with lock:  # both threads write the same temporary file\n    x = 1\n"])
def test_a_useful_comment_passes(source):
    assert kinds(source) == []
