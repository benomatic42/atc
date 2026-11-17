"""Docs in the task-notes tree: names, headers, the derived index, renames with link rewrites.

Loaded by bin/atc (`atc docs`, `atc mv`, and the doc lines of `atc check`). Format: SPEC.md "Docs".
Proposal: state/tasks atc/docs-hygiene/2026-11-13--proposal.md.
"""

import fnmatch
import json
import os
import re
import subprocess
import sys
from datetime import date

DOC_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})--[a-z0-9][a-z0-9.+-]*\.md$")
DATED_DIR = re.compile(r"^\d{4}-\d{2}-\d{2}(--.+)?$")
ANY_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
FIELD = re.compile(r"^([A-Z][a-z]+): (.*\S)\s*$")
STATUSES = ("draft", "current", "superseded", "done", "archived")
KINDS = ("living", "snapshot")
EXEMPT_NAMES = {"TODO.md", "README.md", "SKILL.md"}
SKIP_TOP = {"reviews", "board", "archive"}
PASTE = re.compile(r"--(pr|issue|commit)(-|\.md$)")  # paste-ready text: no header
IGNORE_FILE = ".docs-ignore"  # fnmatch globs, one per line, tree-relative: generated files, copies
TEXT_EXT = (".md", ".txt", ".sh", ".py", ".toml", ".json", ".tsv", ".yaml", ".yml", ".ts", ".sql")
# Not rewritten: raw run logs and transcripts are records of what a tool saw.
RECORD_EXT = (".jsonl", ".log")
TREE_PREFIX = re.compile(r"^(?:/opt/workspace/)?state/tasks/")
# A path-like token: an optional state/tasks prefix, then segments; stops at spaces, quotes, brackets, `#`, `:`.
TOKEN = re.compile(r"(?<![\w./+-])((?:/opt/workspace/)?(?:state/tasks/)?(?:\.{1,2}/)*[\w+-][\w.+-]*(?:/[\w.+-]+)*/?)")
MAX_TEXT = 2_000_000
ARCHIVE_AFTER_DAYS = 14
# Names and headers are linted for docs added on or after this day, and for every doc already
# named YYYY-MM-DD--name.md (a migrated topic is all of those).
CUTOVER = os.environ.get("ATC_DOCS_SINCE", "2026-11-17")


def _git(root, *args, check=True):
    p = subprocess.run(["git", "-C", str(root), *args], check=False, capture_output=True, text=True)
    if check and p.returncode:
        sys.exit(f"atc: git {args[0]} failed:\n{(p.stderr or p.stdout).strip()}")
    return p


def tracked(root):
    return [x for x in _git(root, "ls-files", "-z").stdout.split("\0") if x]


def ignore_globs(root):
    f = root / IGNORE_FILE
    if not f.exists():
        return []
    return [x.strip() for x in f.read_text().splitlines() if x.strip() and not x.startswith("#")]


def exempt(path, globs=()):
    """Why a tracked .md is not a doc under the naming rule, or None if it is one."""
    parts = path.split("/")
    base = parts[-1]
    if len(parts) < 2 or parts[0] in SKIP_TOP:
        return "outside topics"
    if base in EXEMPT_NAMES:
        return "name"
    if parts[-2] in ("issues", "prs") and re.fullmatch(r"\d+\.md", base):
        return "keyed"
    if any(DATED_DIR.match(p) for p in parts[1:-1]) or any(p == "archive" for p in parts[1:-1]):
        return "dated dir"
    if any(fnmatch.fnmatch(path, g) for g in globs):
        return IGNORE_FILE
    return None


def header(text):
    """Fields of the header: consecutive `Key: value` lines after the `# title` (lowercased keys)."""
    lines = text.splitlines()
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines) and lines[i].startswith("# "):
        i += 1
        while i < len(lines) and not lines[i].strip():
            i += 1
    out = {}
    while i < len(lines):
        m = FIELD.match(lines[i])
        if not m:
            break
        out.setdefault(m[1].lower(), m[2])
        i += 1
    return out


def title(text):
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
        if line.strip():
            return line.strip()[:70]
    return ""


def status_word(st):
    return (st or "").split(";")[0].split()[0].lower() if st and st.split() else ""


def superseded_target(st):
    m = re.match(r"^superseded by (\S+)", st or "", re.IGNORECASE)
    return m[1].strip("`") if m else None


def resolve_in(root, frm, ref):
    """A tree-relative path for `ref` written in file `frm`: file-relative first, then tree-relative."""
    ref = ref.strip("`")
    if ref.startswith("/opt/workspace/state/tasks/") or TREE_PREFIX.match(ref):
        return TREE_PREFIX.sub("", ref)
    rel = os.path.normpath(os.path.join(os.path.dirname(frm), ref))
    if (root / rel).exists() or ref.startswith(("./", "../")):
        return rel
    return os.path.normpath(ref)


def docs(root):
    """Every tracked doc (not exempt): (path, fields, title, name date or None)."""
    globs = ignore_globs(root)
    out = []
    for p in tracked(root):
        if not p.endswith(".md") or exempt(p, globs):
            continue
        try:
            text = (root / p).read_text(errors="replace")
        except OSError:
            continue
        m = DOC_NAME.match(os.path.basename(p))
        out.append((p, header(text), title(text), m[1] if m else None))
    return out


def added_since(root, since):
    out = _git(root, "log", f"--since={since}T00:00:00", "--diff-filter=A", "--name-only", "--format=", check=False)
    return {x for x in out.stdout.splitlines() if x}


def last_edits(root, paths):
    """Per path, the date of its last commit that is not a `Docs-mv:` one (renames, link rewrites).

    One `git log --follow` per path: called for current/draft snapshots only, a handful."""
    seen = {}
    for p in paths:
        out = _git(
            root,
            "log",
            "--follow",
            "--format=%cs %(trailers:key=Docs-mv,valueonly,separator=%x2C)",
            "--",
            p,
            check=False,
        )
        for line in out.stdout.splitlines():
            d, _, mv = line.partition(" ")
            if d and not mv.strip():
                seen[p] = d
                break
    return seen


# --- atc check -----------------------------------------------------------------------------------


def lint(root, today=None):
    """`style:` lines for the docs (SPEC "Docs"); they never change the exit status."""
    today = today or date.today().isoformat()
    all_docs = docs(root)
    new = added_since(root, CUTOVER)
    by_path = {p: (f, t, d) for p, f, t, d in all_docs}
    lines = []
    scoped = [x for x in all_docs if x[3] or x[0] in new]
    edits = last_edits(
        root,
        [
            p
            for p, f, _, d in scoped
            if d and f.get("kind", "").lower() == "snapshot" and status_word(f.get("status")) in ("current", "draft")
        ],
    )
    for p, f, _, d in scoped:
        base = os.path.basename(p)
        if not d:
            lines.append(f"{p}: name is not YYYY-MM-DD--<name>.md")
        if PASTE.search(base):
            continue
        missing = [k.capitalize() for k in ("status", "kind", "updated") if k not in f]
        if missing:
            lines.append(f"{p}: header lacks {', '.join(missing)}")
        st = status_word(f.get("status"))
        if "status" in f and st not in STATUSES:
            lines.append(f"{p}: Status {f['status']!r} is not one of {', '.join(STATUSES)}")
        if "kind" in f and f["kind"].lower() not in KINDS:
            lines.append(f"{p}: Kind {f['kind']!r} is not living or snapshot")
        if "updated" in f and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", f["updated"].split()[0]):
            lines.append(f"{p}: Updated {f['updated']!r} is not YYYY-MM-DD")
        last = edits.get(p)
        if d and last and st in ("current", "draft") and f.get("kind", "").lower() == "snapshot" and last > d:
            lines.append(f"{p}: snapshot edited on {last}, after its date: make it living or start a new doc")
        in_archive = "/archive/" in f"/{p}"
        if st == "archived" and not in_archive:
            lines.append(f"{p}: Status archived, but not under <topic>/archive/")
    # Supersession pairs, for every doc that names one (old docs included).
    for p, f, _, _ in all_docs:
        tgt = superseded_target(f.get("status"))
        if tgt:
            t = resolve_in(root, p, tgt)
            if not (root / t).exists():
                lines.append(f"{p}: superseded by {tgt}: no such file")
            elif t in by_path and resolve_in(root, t, by_path[t][0].get("supersedes", "")) != p:
                lines.append(f"{p}: superseded by {t}, which has no `Supersedes: {p}`")
        sup = f.get("supersedes")
        if sup:
            s = resolve_in(root, p, sup)
            if not (root / s).exists():
                lines.append(f"{p}: Supersedes {sup}: no such file")
            elif s in by_path:
                back = superseded_target(by_path[s][0].get("status"))
                if not back or resolve_in(root, s, back) != p:
                    lines.append(f"{p}: supersedes {s}, whose Status does not say `superseded by {p}`")
    # Archive: docs under <topic>/archive/ (not the top-level archive/) should say so.
    for p in tracked(root):
        parts = p.split("/")
        if p.endswith(".md") and len(parts) > 2 and parts[0] not in SKIP_TOP and "archive" in parts[1:-1]:
            f = header((root / p).read_text(errors="replace"))
            if "status" in f and status_word(f["status"]) != "archived":
                lines.append(f"{p}: under archive/, but Status is {f['status']!r}")
    # Dead links, in the linted docs and in every TODO.md and README.md.
    for p in sorted(
        {x[0] for x in scoped}
        | {
            x
            for x in tracked(root)
            if os.path.basename(x) in ("TODO.md", "README.md") and x.split("/")[0] not in SKIP_TOP
        }
    ):
        if p in by_path and frozen(by_path[p][0]):
            continue  # e.g. a rename plan, whose paths do not exist yet
        dead = dead_links(root, p)
        if len(dead) == 1:
            lines.append(f"{p}: link does not resolve: {dead[0]}")
        elif dead:
            lines.append(f"{p}: {len(dead)} links do not resolve: {', '.join(dead[:3])}, ...")
    return [f"style: {x}" for x in lines]


def dead_links(root, p):
    """Links to task-notes paths that do not exist: markdown links, and tree paths in backticks."""
    text = (root / p).read_text(errors="replace")
    topics = {x.name for x in root.iterdir() if x.is_dir() and not x.name.startswith(".")}
    out = []
    cands = [m[1] for m in re.finditer(r"\]\(([^)\s#]+)", text)]
    cands += [m[1] for m in re.finditer(r"`([^`\s]+?/[^`\s]+?)`", text)]
    for ref in dict.fromkeys(cands):
        if any(x in ref for x in ("://", "YYYY", "<", "*", "{", "...", "//", ":")):
            continue  # URLs, patterns, elisions, `file:line` (a source path)
        r = ref.split("#")[0]
        if not r.endswith((".md", "/")):
            continue  # source files share topic names (uc/src/...): only docs and dirs count
        if r.startswith("/") and not r.startswith("/opt/workspace/state/tasks/"):
            continue
        local = r.startswith(("/", "./", "../")) or TREE_PREFIX.match(r)
        if not local and r.split("/")[0] not in topics and not (root / os.path.dirname(p) / r).exists():
            continue  # a path in some source repo, not ours
        t = resolve_in(root, p, r)
        if t and not (root / t).exists():
            out.append(ref)
    return out


# --- atc docs ------------------------------------------------------------------------------------


def cmd_docs(args, root):
    rows = []
    for p, f, t, d in docs(root):
        topic = p.split("/")[0]
        if args.topic and topic != args.topic:
            continue
        st = status_word(f.get("status")) or "?"
        rows.append(
            {
                "path": p,
                "topic": topic,
                "title": t,
                "date": d,
                "status": st,
                "status_line": f.get("status"),
                "kind": f.get("kind"),
                "updated": f.get("updated"),
                "archive": "/archive/" in f"/{p}",
            }
        )
    # Archived docs live in dated dirs or plain archive/: count them per topic.
    arch = {}
    for p in tracked(root):
        parts = p.split("/")
        in_archive = p.endswith(".md") and parts[0] not in SKIP_TOP and "archive" in parts[1:-1]
        if in_archive and (not args.topic or parts[0] == args.topic):
            arch[parts[0]] = arch.get(parts[0], 0) + 1
    if args.json:
        for r in rows:
            print(json.dumps(r))
        return
    order = {"current": 0, "draft": 0, "?": 1, "superseded": 2, "done": 2, "archived": 3}

    def key(r):
        d = (r["updated"] or r["date"] or "")[:10]
        d = int(d.replace("-", "")) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) else 0
        return (r["topic"], order.get(r["status"], 1), -d, r["path"])

    topic = None
    for r in sorted(rows, key=key):
        if r["archive"] and not args.all:
            continue
        if r["topic"] != topic:
            topic = r["topic"]
            print(f"{topic}/" + (f"  ({arch[topic]} in archive/)" if arch.get(topic) else ""))
        live = r["status"] in ("current", "draft")
        if not live and r["status"] != "?" and not args.all:
            rel = r["path"][len(topic) + 1 :]
            print(
                f"    {r['status']:<10} {rel}"
                + (f" -> {superseded_target(r['status_line'])}" if r["status"] == "superseded" else "")
            )
            continue
        st = "no header" if r["status"] == "?" else r["status"]
        upd = (r["updated"] or "")[:10]
        print(f"  {st:<10} {upd:<10} {r['path'][len(topic) + 1 :]}  {r['title']}".rstrip())


# --- atc mv --------------------------------------------------------------------------------------


def frozen(fields):
    """`Links: frozen`: a doc whose paths are data (a rename plan), neither linted nor rewritten."""
    return fields.get("links", "").lower().startswith("frozen")


def text_files(root, files):
    for p in files:
        if p == "atc/claims.log" or not p.endswith(TEXT_EXT) or p.endswith(RECORD_EXT):
            continue
        full = root / p
        try:
            if full.stat().st_size > MAX_TEXT:
                continue
            data = full.read_bytes()
        except OSError:
            continue
        if b"\0" in data:
            continue
        text = data.decode(errors="surrogateescape")
        if p.endswith(".md") and frozen(header(text)):
            continue
        yield p, text


def mapped(path, moves):
    """The new path of `path` under the moves (file or dir prefixes), or None if it does not move."""
    for old, new in moves:
        if path == old:
            return new
        if path.startswith(old + "/"):
            return new + path[len(old) :]
    return None


def rewrite(text, src_old, src_new, moves, exists_old):
    """Rewrite the path tokens in one file (at src_old before the moves, src_new after)."""
    changed = 0

    def sub(m):
        nonlocal changed
        tok = m.group(1)
        trail = ""
        while tok and tok[-1] in ".,;" and not tok.endswith(("..", "/.")):
            trail, tok = tok[-1] + trail, tok[:-1]
        if "/" not in tok and not tok.endswith(TEXT_EXT + (".md",)):
            return m.group(0)
        slash = tok.endswith("/") and len(tok) > 1
        body = tok.rstrip("/") if slash else tok
        prefix = ""
        pm = TREE_PREFIX.match(body)
        if pm:
            prefix, body = pm.group(0), body[pm.end() :]
            target, style = os.path.normpath(body), "tree"
        else:
            fr = os.path.normpath(os.path.join(os.path.dirname(src_old), body))
            if body.startswith(("./", "../")) or (fr in exists_old and not fr.startswith("..")):
                target, style = fr, "rel"
            else:
                target, style = os.path.normpath(body), "tree"
        if target.startswith("..") or target not in exists_old:
            return m.group(0)
        new_target = mapped(target, moves) or target
        if style == "tree":
            if new_target == target:
                return m.group(0)
            out = prefix + new_target
        else:
            if new_target == target and os.path.dirname(src_old) == os.path.dirname(src_new):
                return m.group(0)
            out = os.path.relpath(new_target, os.path.dirname(src_new) or ".")
            if body.startswith("./") and not out.startswith("."):
                out = "./" + out
        changed += 1
        return out + ("/" if slash else "") + trail

    new = TOKEN.sub(sub, text)
    return new, changed


def parse_moves(args, root):
    pairs = list(args.paths)
    if args.map:
        with open(args.map) as f:
            for line in f:
                if line.strip() and not line.startswith("#"):
                    pairs += line.rstrip("\n").split("\t")[:2]
    if len(pairs) % 2:
        sys.exit("atc: mv takes OLD NEW pairs (or --map FILE with OLD<TAB>NEW lines)")
    moves = []
    for old, new in zip(pairs[::2], pairs[1::2]):
        old, new = (TREE_PREFIX.sub("", x.rstrip("/")) for x in (old, new))
        for x in (old, new):
            top = x.split("/")[0]
            bad = x.startswith(("/", "-", "..")) or "/" not in x or top in ("archive", "board", ".git")
            bad = bad or (top == "reviews" and not args.reviews) or x == "atc/claims.log"
            if bad or (os.path.basename(x) == "TODO.md" and x.count("/") == 1):
                sys.exit(f"atc: refusing {x!r}: name docs or dirs inside a topic (not a topic, TODO.md or claims.log)")
        moves.append((old, new))
    return moves


def cmd_mv(args, root, agent, held, commit_fn):
    moves = parse_moves(args, root)
    files = tracked(root)
    exists_old = set(files)
    for f in files:
        d = os.path.dirname(f)
        while d:
            exists_old.add(d)
            d = os.path.dirname(d)
    olds = [o for o, _ in moves]
    problems = []
    for old, new in moves:
        if old not in exists_old:
            problems.append(f"{old}: not tracked")
        if (root / new).exists() or new in exists_old:
            problems.append(f"{new}: exists")
        dirty = _git(root, "--literal-pathspecs", "status", "--porcelain", "--", old).stdout
        if dirty.strip():
            problems.append(f"{old}: uncommitted changes:\n{dirty.rstrip()}")
    topics = sorted({o.split("/")[0] for o in olds} | {n.split("/")[0] for _, n in moves})
    busy = [f"{r} (by {a})" for r, (a, _) in held.items() if r.split("/")[0] in topics and a != agent]
    if busy and not args.despite_claims:
        problems.append(
            "held by other agents (ask them to commit and pause, then use --despite-claims):\n  " + "\n  ".join(busy)
        )
    # Plan the rewrites: every tracked text file, read at its old path.
    plan, dirty_refs = [], []
    for p, text in text_files(root, files):
        np_ = mapped(p, moves) or p
        new_text, n = rewrite(text, p, np_, moves, exists_old)
        if n:
            if p not in olds and _git(root, "--literal-pathspecs", "status", "--porcelain", "--", p).stdout.strip():
                dirty_refs.append(p)
            else:
                plan.append((p, np_, new_text, n))
    if dirty_refs and not args.skip_dirty:
        problems.append(
            "files to rewrite have uncommitted changes (commit them, or --skip-dirty to leave them):\n  "
            + "\n  ".join(dirty_refs)
        )
    outside = outside_hits(root, olds)
    print("renames:")
    for old, new in moves:
        print(f"  {old} -> {new}")
    print(f"rewrites: {sum(n for *_, n in plan)} in {len(plan)} files")
    for p, np_, _, n in plan:
        print(f"  {np_}: {n}")
    for p in dirty_refs:
        print(f"  {p}: SKIPPED, uncommitted changes" if args.skip_dirty else f"  {p}: uncommitted changes")
    if outside:
        print("outside the tree (not edited; tell their owners):")
        for x in outside:
            print(f"  {x}")
    if problems:
        sys.exit("atc: mv refused:\n" + "\n".join(problems))
    if args.dry_run:
        return
    # Commit 1: the renames only, so `git log --follow` sees pure moves.
    for old, new in moves:
        (root / new).parent.mkdir(parents=True, exist_ok=True)
        _git(root, "mv", "--", old, new)
    trailer = ", ".join(topics)
    body = "\n".join(f"{o}\t{n}" for o, n in moves)
    msg = f"chore(tasks): mv {len(moves)} doc path(s) in {trailer}\n\n{body}"
    touched_moves = [x for o, n in moves for x in (o, n)]
    commit_fn(touched_moves, msg, agent, [f"Docs-mv: {trailer}"])
    # Commit 2: the link rewrites.
    if plan:
        for _, np_, new_text, _ in plan:
            (root / np_).write_bytes(new_text.encode(errors="surrogateescape"))
        commit_fn(
            [np_ for _, np_, _, _ in plan],
            f"chore(tasks): rewrite links after mv in {trailer}",
            agent,
            [f"Docs-mv: {trailer}"],
        )


def outside_hits(root, olds):
    """Mentions of the old paths outside the tree: config/ (by path) and branch workboard (board/)."""
    out = []
    cfg = os.environ.get("ATC_CONFIG", "/opt/workspace/config")
    if os.path.isdir(cfg):
        pats = [x for o in olds for x in (o, f"state/tasks/{o}")]
        args = ["grep", "-rlF", "--exclude-dir=.git", "--exclude-dir=local", "--exclude-dir=__pycache__"]
        for o in pats:
            args += ["-e", o]
        p = subprocess.run([*args, cfg], capture_output=True, text=True, check=False)
        out += [f"config: {x}" for x in p.stdout.splitlines()]
    if _git(root, "rev-parse", "-q", "--verify", "refs/heads/workboard", check=False).returncode == 0:
        args = ["grep", "-lF"]
        for o in olds:
            args += ["-e", o]
        p = _git(root, *args, "workboard", "--", "board", check=False)
        out += [f"branch workboard: {x.split(':', 1)[-1]}" for x in p.stdout.splitlines()]
    return sorted(set(out))
