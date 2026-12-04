"""This program against the tool it replaces, on the whole corpus.

The two must give the same verdict on every case, except where the case names the reason
they differ (`difference` in corpus.py). A disagreement nobody listed fails, and so does a
listed difference that no longer exists: the list is the record of every behaviour this
program changes, and it has to stay true.
"""

from __future__ import annotations

import pytest
from corpus import CASES
from helpers import run_library

pytestmark = pytest.mark.docker


def old_verdict(status: int | None, log: str) -> str:
    if status == 0:
        return "accepts"
    if "Traceback (most recent call last)" in log:
        return "crashes"
    return "rejects"


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_same_verdict_as_the_old_tool(case, old_tool_runs):
    status, log, _ = old_tool_runs[case.name]
    old = old_verdict(status, log)
    new = "accepts" if run_library(case).accepted else "rejects"
    agree = (old == "accepts") == (new == "accepts")
    tail = "\n".join(log.splitlines()[-6:])
    if case.difference is None:
        assert agree, (
            f"the old tool {old} this file and the new one {new} it, and the case names "
            f"no reason for the difference.\nOld tool said:\n{tail}"
        )
    else:
        assert not agree, (
            f"the case says the tools differ ({case.difference}), but both of them "
            f"{'accept' if new == 'accepts' else 'reject'} the file.\nOld tool said:\n{tail}"
        )
