"""Reproduce the source-search baseline; render the linked-list and matrix views."""
import argparse
import csv
from collections import defaultdict
from pathlib import Path
import re
import subprocess
import time

HERE = Path(__file__).resolve().parent
REVISIONS = {
    "srcly": "dd1885ce6a93974f149d4aef33d6fef867b5e99f",
    "draftably": "04650908b0f17fa4b9bc09a46e268b96577507b4",
}
SCOPES = {
    "srcly": ["client/src", "client/e2e", "server/tests", "engine/test", "scripts", ".github/workflows"],
    "draftably": ["tests", "scripts", "packages", ".github/workflows", "docs/CHECKS.md", "package.json"],
}

def rows(name):
    with (HERE / name).open() as f:
        return list(csv.DictReader(f, delimiter="\t"))

def link(row):
    sha = REVISIONS[row["repo"]]
    return f'[{row["id"]}](https://github.com/byronwall/{row["repo"]}/blob/{sha}/{row["path"]}#L{row["line"]})'

def write(name, content, check):
    path = HERE / name
    if check:
        assert path.read_text() == content, f"{name} differs"
    else:
        path.write_text(content)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--srcly", type=Path, required=True)
    parser.add_argument("--draftably", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    roots = {"srcly": args.srcly, "draftably": args.draftably}
    witnesses = rows("witnesses.tsv")
    known = {r["id"]: r for r in witnesses}
    assert len(known) == len(witnesses), "duplicate IDs"
    for r in witnesses:
        origin = subprocess.check_output(
            ["git", "-C", roots[r["repo"]], "show", f'{REVISIONS[r["repo"]]}:{r["path"]}'],
            text=True,
        ).splitlines()
        assert origin[int(r["line"]) - 1].strip(), r["id"]
    index = ["# Linked-list control", "", "One row per witness, ordered by source path within each repo.",
             "The same setup, lane, assertion and limit appear in the matrix. Use Find as usual.", ""]
    matrix = ["# Behavior matrix", "", "Start with a behavior, then compare what each check establishes.", "",
              "A row is a source observation, not a passing run. Missing rows mean not mapped.", ""]
    header = ["| Source | Check | Executed path | Lane | Establishes | Does not establish |",
              "|---|---|---|---|---|---|"]
    def cells(r):
        return "| " + " | ".join([link(r), *[r[k] for k in ("check", "seams", "lane", "proves", "limit")]]) + " |"
    for repo in roots:
        group = [r for r in witnesses if r["repo"] == repo]
        index += [f"## {repo}", *header, *[cells(r) for r in sorted(group, key=lambda x: (x["path"], int(x["line"])))], ""]
        matrix += [f"## {repo}", ""]
        by_claim = defaultdict(list)
        for r in group:
            by_claim[r["claim"]].append(r)
        for claim, items in by_claim.items():
            matrix += [f"### {claim}", "", *header, *map(cells, items), ""]
    write("linked-list.md", "\n".join(index), args.check)
    write("matrix.md", "\n".join(matrix), args.check)

    report = ["# Source-search baseline", "",
              "Exact recorded \x60git grep -Ei\x60 queries on pinned revisions and scoped paths. "
              "The queries are informed by the prompts and by prior knowledge of the repo. "
              "File hits are a retrieval proxy, not a correct answer. Rank is Git path order.", "",
              "| Task | Query | Lines | Files | Expected witness file ranks |", "|---|---|---:|---:|---|"]
    for p in rows("prompts.tsv"):
        repo = p["repo"]
        start = time.perf_counter()
        run = subprocess.run(
            ["git", "-C", roots[repo], "grep", "-I", "-n", "-Ei", "-e", p["source query"],
             REVISIONS[repo], "--", *SCOPES[repo]], capture_output=True, text=True,
        )
        assert run.returncode in (0, 1), run.stderr
        lines = run.stdout.splitlines()
        files = list(dict.fromkeys(line.split(":", 3)[1] for line in lines))
        want = [known[x] for x in p["witness ids"].split() if x != "-"]
        assert all(w["repo"] == repo for w in want)
        ranks = ", ".join(f'{w["id"]}: {files.index(w["path"]) + 1 if w["path"] in files else "miss"}' for w in want)
        report.append(f'| {p["id"]} | `{p["source query"].replace(chr(124), "&#124;")}` | {len(lines)} | {len(files)} | {ranks or "unmapped control"} |')
        print(f"{p['id']} grep: {(time.perf_counter() - start)*1000:.1f} ms (machine only)")
    write("source-search.md", "\n".join(report) + "\n", args.check)

if __name__ == "__main__":
    main()
