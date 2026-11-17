#!/usr/bin/env -S python3 -I
"""Offline tests of `atc docs`, `atc mv` and the doc lines of `atc check` (bin/atc_docs.py).

Run: python3 tests/test_atc_docs.py
"""

import os
import subprocess
import tempfile
from pathlib import Path

ATC = Path(__file__).resolve().parent.parent / "bin" / "atc"

TODO = "# {t} TODO\n\n---\n\n## 2026-11-01: Work\n\nStatus: open\n"


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tasks"
        cfg = Path(tmp) / "config"
        env = {
            **os.environ,
            "TASKS_DIR": str(root),
            "ATC_STATE_DIR": str(Path(tmp) / "state"),
            "ATC_CONFIG": str(cfg),
            "ATC_DOCS_SINCE": "2026-11-04",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        }
        env.pop("TASKS_AGENT", None)

        def run(*args, ok=True):
            p = subprocess.run([ATC, *args], env=env, capture_output=True, text=True, check=False)
            assert (p.returncode == 0) == ok, f"atc {' '.join(args)}: rc={p.returncode}\n{p.stdout}{p.stderr}"
            return p.stdout + ("" if ok else p.stderr)

        def git(*args, date=None):
            e = dict(env)
            if date:
                e["GIT_AUTHOR_DATE"] = e["GIT_COMMITTER_DATE"] = f"{date}T12:00:00Z"
            return subprocess.run(["git", "-C", root, *args], env=e, capture_output=True, text=True, check=True).stdout

        def write(rel, text):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)

        def commit_all(msg, date="2026-11-02"):
            git("add", "-A")
            git("commit", "-q", "-m", msg, date=date)

        def hdr(status="current", kind="living", extra=""):
            return f"Status: {status}\nKind: {kind}\nUpdated: 2026-11-02\n{extra}"

        for t in ("web", "ops"):
            write(f"{t}/TODO.md", TODO.format(t=t))
        git("init", "-q", "-b", "main")
        write(
            "web/2026-11-02--plan.md",
            "# Plan\n\n" + hdr(extra="Supersedes: web/old-plan.md\n") + "\nSee `2026-11-02--notes.md`.\n",
        )
        write("web/old-plan.md", "# Old plan\n\n" + hdr("superseded by 2026-11-02--plan.md", "snapshot") + "\n")
        write(
            "web/2026-11-02--notes.md",
            "# Notes\n\n" + hdr() + "\nPlan: [plan](2026-11-02--plan.md), ops: `ops/sub/2026-11-02--r.md`.\n",
        )
        write(
            "ops/sub/2026-11-02--r.md",
            "# Report\n\n"
            + hdr("done", "snapshot")
            + "\nSibling: [n](../2026-11-02--n.md); web: `/opt/workspace/state/tasks/web/old-plan.md`.\n",
        )
        write("ops/2026-11-02--n.md", "# N\n\n" + hdr() + "\nDead: `web/gone.md`. Source: `web/src/x.cpp:12`.\n")
        write("ops/2026-11-02--pr-thing.md", "fix: a thing\n\nBody for GitHub, no header.\n")
        write("ops/bad name.md", "no header\n")
        write("ops/issues/12.md", "# ops#12\n")
        write(
            "ops/2026-11-02--plan-mv.md",
            "# Rename plan\n\n" + hdr(extra="Links: frozen\n") + "\n`web/old-plan.md` -> `web/zzz.md`\n",
        )
        write("ops/run.jsonl", '{"path": "web/old-plan.md"}\n')
        write("reviews/2026-11-02/r1/report.md", "Reviewed `web/old-plan.md`.\n")
        commit_all("seed")
        # A later edit of the snapshot report, and an undated doc added later.
        write(
            "ops/sub/2026-11-02--r.md",
            (root / "ops/sub/2026-11-02--r.md").read_text().replace("done", "current") + "more\n",
        )
        write("ops/undated.md", "# U\n\nStatus: current\nKind: snapshot\nUpdated: yesterday\n")
        write("ops/2026-11-03--weird.md", "# W\n\nStatus: proposal\nKind: idea\nUpdated: 2026-11-03\n")
        commit_all("edit", date="2026-11-05")

        # ---- atc check: doc lines are style lines, the exit status is 0 ----
        out = run("check")
        lines = [x for x in out.splitlines() if x.startswith("style:")]

        def has(*parts):
            return any(all(p in x for p in parts) for x in lines)

        assert has("ops/undated.md", "name is not"), out
        assert has("ops/undated.md", "Updated 'yesterday'"), out
        assert has("ops/2026-11-03--weird.md", "Status 'proposal'"), out
        assert has("ops/2026-11-03--weird.md", "Kind 'idea'"), out
        assert has("ops/sub/2026-11-02--r.md", "snapshot edited on 2026-11-05"), out
        assert has("ops/2026-11-02--n.md", "link does not resolve: web/gone.md"), out
        assert not has("web/src/x.cpp"), "a file:line source path is not a task-notes link"
        assert not has("ops/2026-11-02--pr-thing.md", "header"), "paste-ready text needs no header"
        assert not has("ops/issues/12.md") and not has("web/TODO.md", "name"), out
        assert not has("ops/2026-11-02--plan-mv.md"), "Links: frozen is not linted"
        assert not has("web/2026-11-02--plan.md", "Supersedes") and not has("web/old-plan.md", "superseded"), out
        assert not has("ops/bad name.md"), "undated docs from before the cutover are old debt, not linted"
        # A one-sided supersession.
        write(
            "web/2026-11-02--plan.md",
            (root / "web/2026-11-02--plan.md").read_text().replace("Supersedes: web/old-plan.md\n", ""),
        )
        assert "has no `Supersedes: web/old-plan.md`" in run("check")
        git("checkout", "--", "web/2026-11-02--plan.md")

        # ---- atc docs ----
        out = run("docs", "web")
        assert out.splitlines()[0] == "web/", out
        assert out.index("current") < out.index("superseded"), out
        assert "superseded old-plan.md -> 2026-11-02--plan.md" in " ".join(out.split()), out
        assert "no header" in run("docs", "ops")
        run("docs", "nope", ok=False)
        assert '"status": "current"' in run("docs", "--json")

        # ---- atc mv: refusals ----
        head = git("rev-parse", "HEAD")
        run("mv", "web/old-plan.md", "web/2026-10-30--old-plan.md", ok=False)  # no --as
        err = run("mv", "web/old-plan.md", "web/2026-11-02--plan.md", "--as", "M", ok=False)
        assert "exists" in err, err
        err = run("mv", "reviews/2026-11-02/r1/report.md", "web/x.md", "--as", "M", ok=False)
        assert "refusing" in err, err
        for bad in (("web", "web2"), ("web/TODO.md", "web/2026-11-01--todo.md"), ("web/old-plan.md", "archive/x.md")):
            assert "refusing" in run("mv", *bad, "--as", "M", ok=False), bad
        write("ops/2026-11-02--n.md", (root / "ops/2026-11-02--n.md").read_text() + "owner edit, `web/old-plan.md`\n")
        err = run("mv", "web/old-plan.md", "web/2026-10-30--old-plan.md", "--as", "M", ok=False)
        assert "uncommitted changes" in err and "ops/2026-11-02--n.md" in err, err
        git("checkout", "--", "ops/2026-11-02--n.md")
        (root / "atc").mkdir(exist_ok=True)
        (root / "atc/claims.log").write_text("2026-11-05T00:00:00Z OTHER claim web/2026-11-01: Work\n")
        err = run("mv", "web/old-plan.md", "web/2026-10-30--old-plan.md", "--as", "M", ok=False)
        assert "held by other agents" in err and "OTHER" in err, err
        # A dry run changes nothing and lists the hits outside the tree.
        cfg.mkdir()
        (cfg / "ATC.md").write_text("see state/tasks/web/old-plan.md\n")
        out = run("mv", "web/old-plan.md", "web/2026-10-30--old-plan.md", "--dry-run", "--despite-claims", "--as", "M")
        assert "config: " in out and "ATC.md" in out, out
        assert git("rev-parse", "HEAD") == head and (root / "web/old-plan.md").exists()
        (root / "atc/claims.log").unlink()

        # ---- atc mv: a file and a dir, with the rewrites ----
        plan = Path(tmp) / "map.tsv"
        plan.write_text("web/old-plan.md\tweb/2026-10-30--old-plan.md\nops/sub\tops/sub2\n")
        run("mv", "--map", str(plan), "--as", "M")
        log = git("log", "-2", "--format=%s%n%(trailers:key=Docs-mv,valueonly)%n%(trailers:key=Agent,valueonly)")
        assert (
            "rewrite links after mv in ops, web" in log and "mv 2 doc path(s)" in log and log.count("ops, web") == 4
        ), log
        names = git("show", "-M", "--name-status", "--format=", "HEAD~1")
        assert "R100\tweb/old-plan.md\tweb/2026-10-30--old-plan.md" in names, names
        assert "R100\tops/sub/2026-11-02--r.md\tops/sub2/2026-11-02--r.md" in names, names
        plan_md = (root / "web/2026-11-02--plan.md").read_text()
        assert "Supersedes: web/2026-10-30--old-plan.md" in plan_md, plan_md
        old = (root / "web/2026-10-30--old-plan.md").read_text()
        assert "superseded by 2026-11-02--plan.md" in old, "an unmoved target, same dir: unchanged"
        notes = (root / "web/2026-11-02--notes.md").read_text()
        assert "`ops/sub2/2026-11-02--r.md`" in notes, notes
        r = (root / "ops/sub2/2026-11-02--r.md").read_text()
        assert "[n](../2026-11-02--n.md)" in r, "the moved file's relative link to an unmoved sibling still works: " + r
        assert "`/opt/workspace/state/tasks/web/2026-10-30--old-plan.md`" in r, r
        assert "`web/2026-10-30--old-plan.md`" in (root / "reviews/2026-11-02/r1/report.md").read_text()
        assert "web/old-plan.md" in (root / "ops/run.jsonl").read_text(), "run logs are records: not rewritten"
        assert "`web/old-plan.md` -> `web/zzz.md`" in (root / "ops/2026-11-02--plan-mv.md").read_text(), "frozen"
        assert "state/tasks/web/old-plan.md" in (cfg / "ATC.md").read_text(), "config is never edited"
        assert not git("status", "--porcelain"), git("status", "--porcelain")
        assert len(git("log", "--follow", "--format=%s", "--", "ops/sub2/2026-11-02--r.md").splitlines()) == 4
        # Rewrites and moves do not count as edits of a snapshot.
        assert "snapshot edited" in run("check")  # the real 11-05 edit still does
        # --skip-dirty leaves a dirty referrer alone and says so.
        write("ops/2026-11-02--n.md", (root / "ops/2026-11-02--n.md").read_text() + "`web/2026-11-02--notes.md`\n")
        out = run("mv", "web/2026-11-02--notes.md", "web/2026-11-02--notes-a.md", "--skip-dirty", "--as", "M")
        assert "SKIPPED" in out and "web/2026-11-02--notes.md`" in (root / "ops/2026-11-02--n.md").read_text(), out
    print("ok")


if __name__ == "__main__":
    main()
