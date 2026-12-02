#!/usr/bin/env -S python3 -I
"""`atc note` keeps field lines (Kind:, Parent:, Blocks:, To:, Source:, ...) as fields. Run: python3 tests/test_atc_note_fields.py"""

import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ATC = Path(__file__).resolve().parent.parent / "bin" / "atc"
FAILS, COUNT = [], [0]


def check(name, cond):
    COUNT[0] += 1
    if not cond:
        print("FAIL " + name)
        FAILS.append(name)


def main():
    repo = Path(tempfile.mkdtemp()) / "tasks"
    (repo / "atc").mkdir(parents=True)
    (repo / "atc" / "claims.log").write_text("")
    env = {
        **os.environ,
        "TASKS_DIR": str(repo),
        "ATC_STATE_DIR": str(repo.parent / "state"),
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }
    subprocess.run(["git", "-C", str(repo), "init", "-q", "-b", "main"], check=True)

    def atc(*a, stdin=""):
        r = subprocess.run([str(ATC), *a], input=stdin, capture_output=True, text=True, env=env, check=False)
        return r.returncode, r.stdout, r.stderr

    atc("create", "az", "--as", "T")
    d = datetime.now().date().isoformat()
    parent = f"az/{d}: The work item with a long title that would wrap at seventy-nine columns if it were prose"
    atc("note", "az", parent[len(f"az/{d}: ") :], "--as", "T")
    body = (
        f"Kind: question\nParent: {parent}\nBlocks: merge of the fix (and whether it rides the next release)\n\n"
        "Context of the question, a paragraph of prose that is long enough to be wrapped by the tool at the "
        "usual width.\n\n- [1] yes\n- [2] no\n"
    )
    code, _out, _err = atc("note", "az", "Which way?", "--as", "T", stdin=body)
    text = (repo / "az" / "TODO.md").read_text()
    entry = text.split(f"## {d}: Which way?\n", 1)[1]
    check("note: exit 0", code == 0)
    check(
        "fields right under Status, one per line, not wrapped",
        entry.startswith(
            f"\nStatus: open\nKind: question\nParent: {parent}\n"
            "Blocks: merge of the fix (and whether it rides the next release)\n\n"
        ),
    )
    check(
        "the prose after them still wraps",
        "Context of the question" in entry and all(len(line) <= 79 for line in entry.split("\n\n", 2)[2].splitlines()),
    )
    code, _out, _err = atc("check")
    check("atc check reads them: a question with options, no style complaint about options", code == 0)
    code, _out, _err = atc(
        "note",
        "az",
        "Flags",
        "--as",
        "T",
        "--kind",
        "question",
        "--parent",
        parent,
        "--blocks",
        "x",
        stdin="Kind: request\n\nbody\n",
    )
    entry = (repo / "az" / "TODO.md").read_text().split(f"## {d}: Flags\n", 1)[1]
    check(
        "flags set fields; a flag wins over the same key in the body",
        entry.startswith(f"\nStatus: open\nKind: question\nParent: {parent}\nBlocks: x\n\nbody"),
    )
    code, _out, _err = atc(
        "note", "az", "Prose first", "--as", "T", stdin="Note: this is prose, not a field.\nKind: question\n"
    )
    entry = (repo / "az" / "TODO.md").read_text().split(f"## {d}: Prose first\n", 1)[1]
    check(
        "only leading lines with a field key count (Note: is prose)",
        entry.startswith("\nStatus: open\n\nNote: this is prose"),
    )
    print(f"{COUNT[0]} checks, {len(FAILS)} failed" if FAILS else f"{COUNT[0]} checks, all ok")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
