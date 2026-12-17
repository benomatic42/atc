#!/usr/bin/env -S python3 -I
"""End-to-end test of bin/owner-push against throwaway local repos. Run: python3 tests/test_owner_push.py"""

import os
import subprocess
import tempfile
from pathlib import Path

OWNER_PUSH = Path(__file__).resolve().parent.parent / "bin" / "owner-push"


def main():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        env = {
            **os.environ,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
            # the target "GitHub" is a directory of bare repos: <tmp>/gh/<owner>/<repo>.git
            "OWNER_PUSH_FETCH_BASE": str(tmp / "gh"),
            "OWNER_PUSH_PUSH_BASE": str(tmp / "gh") + "/",
        }

        def git(*args, cwd=None):
            return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout

        def run(*args, ok=True):
            p = subprocess.run([str(OWNER_PUSH), *args], env=env, capture_output=True, text=True, check=False)
            assert (p.returncode == 0) == ok, f"owner-push {args}: rc={p.returncode}\n{p.stdout}{p.stderr}"
            return p.stdout, p.stderr

        fork = tmp / "fork.git"
        target = tmp / "gh" / "author" / "repo.git"
        git("init", "-q", "--bare", str(fork))
        target.parent.mkdir(parents=True)
        git("init", "-q", "--bare", str(target))
        wt = tmp / "wt"
        git("init", "-q", "-b", "fix/x", str(wt))
        git("remote", "add", "benomatic42", str(fork), cwd=wt)
        (wt / "f").write_text("1\n")
        git("add", "f", cwd=wt)
        git("commit", "-q", "-m", "one", cwd=wt)
        git("push", "-q", str(target), "fix/x:refs/heads/head-x", cwd=wt)
        (wt / "f").write_text("2\n")
        git("commit", "-q", "-am", "two", cwd=wt)
        ours = git("rev-parse", "HEAD", cwd=wt).strip()

        # not on benomatic42 yet: refused, with the push to make
        _, err = run(str(wt), "author/repo", "head-x", ok=False)
        assert "push it first" in err and "git push benomatic42 refs/heads/fix/x" in err, err
        git("push", "-q", "benomatic42", "fix/x:refs/heads/fix/x", cwd=wt)

        # fast-forward: a plain push from FETCH_HEAD, no lease, no local branch names
        out, _ = run(str(wt), "author/repo", "head-x")
        assert out.strip() == (
            f"git fetch {fork} refs/heads/fix/x && git push {target} FETCH_HEAD:refs/heads/head-x"
        ), out
        # the printed line works from another clone that has none of the box's branches
        laptop = tmp / "laptop"
        git("clone", "-q", str(target), str(laptop))
        subprocess.run(out, shell=True, cwd=laptop, env=env, check=True, capture_output=True)
        assert git("rev-parse", "refs/heads/head-x", cwd=target).strip() == ours

        # a target head that is not an ancestor: refused without --allow-force
        git("commit", "-q", "--amend", "-m", "two, reworded", cwd=wt)
        ours2 = git("rev-parse", "HEAD", cwd=wt).strip()
        git("push", "-q", "-f", "benomatic42", "fix/x:refs/heads/fix/x", cwd=wt)
        _, err = run(str(wt), "author/repo", "head-x", ok=False)
        assert "rerun with --allow-force" in err, err

        # --allow-force anywhere (first, last): a lease on the sha read from the target
        lease = f"--force-with-lease=refs/heads/head-x:{ours}"
        for args in (
            ["--allow-force", str(wt), "author/repo", "head-x"],
            [str(wt), "author/repo", "head-x", "--allow-force"],
        ):
            out, err = run(*args)
            assert lease in out and "(force, leased)" in err, (args, out, err)
        subprocess.run(out, shell=True, cwd=laptop, env=env, check=True, capture_output=True)
        assert git("rev-parse", "refs/heads/head-x", cwd=target).strip() == ours2

        # no target head yet: a plain push
        out, _ = run(str(wt), "author/repo", "new-head")
        assert "--force-with-lease" not in out and "FETCH_HEAD:refs/heads/new-head" in out, out

        # usage errors: an unknown option, a wrong count
        assert "unknown option --force" in run("--force", str(wt), "author/repo", "head-x", ok=False)[1]
        assert "usage" in run(str(wt), "author/repo", ok=False)[1]
    print("ok")


if __name__ == "__main__":
    main()
