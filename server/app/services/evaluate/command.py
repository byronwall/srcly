"""``srcly eval``: replay stored hand labels against this srcly's findings.

For each label set (repo, commit) it checks the commit out in a temporary
``git worktree add --detach``, links the source checkout's ``node_modules``
folders in and copies its git-ignored ``dist`` build folders (the type-checked
rules need installed packages and built types), runs ``srcly findings --format
json`` there, and removes the worktree. The user's checkout is never changed.

It fails (exit 1) when a rule no longer reports a ``right-act`` hit, or when a
rule's precision on a repo falls below ``baseline.json`` in the labels folder.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from app.services.evaluate.labels import RuleScore, load, score

BASELINE = "baseline.json"
# The labels ship in the srcly repository, next to server/.
DEFAULT_LABELS = Path(__file__).resolve().parents[4] / "eval" / "labels"


def _repo_paths(pairs: list[str]) -> dict[str, Path]:
    paths = {}
    for pair in pairs:
        name, sep, path = pair.partition("=")
        if not sep:
            raise SystemExit(f"--repo {pair}: expected NAME=PATH")
        paths[name] = Path(path).expanduser().resolve()
    return paths


def _add_installed(source: Path, tree: Path) -> list[Path]:
    """
    Make ``tree`` look installed like ``source``: symlink each node_modules
    folder, and copy each package's ``dist`` folder that git does not track
    (a tsconfig ``paths`` entry can point at built types). Copies, so no
    checker can write back into ``source``. Returns the links.
    """
    links = []
    for folder, dirs, files in os.walk(source):
        rel = Path(folder).relative_to(source)
        if (tree / rel).is_dir():
            if "node_modules" in dirs and not (tree / rel / "node_modules").exists():
                link = tree / rel / "node_modules"
                link.symlink_to(Path(folder) / "node_modules", target_is_directory=True)
                links.append(link)
            if "dist" in dirs and "package.json" in files and not (tree / rel / "dist").exists():
                shutil.copytree(Path(folder) / "dist", tree / rel / "dist", symlinks=True)
        dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", "dist")]
    return links


def _findings(source: Path, commit: str, rules: list[str]) -> tuple[dict, int]:
    """srcly findings JSON for ``commit``, run in a temporary worktree of ``source``."""
    with tempfile.TemporaryDirectory(prefix="srcly-eval-") as tmp:
        tree = Path(tmp) / "checkout"
        subprocess.run(
            ["git", "-C", str(source), "worktree", "add", "--detach", "--quiet", str(tree), commit],
            check=True, capture_output=True, text=True,
        )
        links: list[Path] = []
        try:
            links = _add_installed(source, tree)
            cmd = [sys.executable, "-c", "from app.run import main; main()", "findings", str(tree), "--format", "json"]
            for rule in rules:
                cmd += ["--rule", rule]
            # A private cache, so the temporary path leaves nothing in the user's srcly cache.
            env = {**os.environ, "SRCLY_CACHE_DIR": str(Path(tmp) / "cache")}
            app_root = Path(__file__).resolve().parents[3]
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(app_root), env.get("PYTHONPATH")]))
            done = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=tmp)
            if done.returncode != 0:
                raise SystemExit(f"srcly findings failed on {source} at {commit[:7]}:\n{done.stderr[-2000:]}")
            return json.loads(done.stdout), len(links)
        finally:
            for link in links:
                link.unlink()
            subprocess.run(["git", "-C", str(source), "worktree", "remove", "--force", str(tree)], capture_output=True)
            subprocess.run(["git", "-C", str(source), "worktree", "prune"], capture_output=True)


def _pct(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.0%}"


def _table(scores: dict[str, RuleScore], baseline: dict[str, float | None], na: dict[str, str]) -> list[str]:
    lines = [
        "| rule | hits | labelled | still reported (act / noise / wrong) | right-act lost | unlabelled | precision | baseline |",
        "| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |",
    ]
    for rule, s in sorted(scores.items()):
        if not s.labelled:
            continue
        r = s.reported
        hits = f"N/A ({s.hits} found)" if rule in na else str(s.hits)
        lines.append(
            f"| {rule} | {hits} | {s.labelled} | {s.labelled_reported} ({r['right-act']} / {r['right-noise']} / {r['wrong']}) "
            f"| {s.lost['right-act']} | {s.unlabelled} | {_pct(s.precision)} | {_pct(baseline.get(rule))} |"
        )
    return lines


def run(labels_dir: Path | None, repo_args: list[str], fmt: str = "md", write_baseline: bool = False) -> int:
    folder = (labels_dir or DEFAULT_LABELS).resolve()
    if not folder.is_dir():
        raise SystemExit(f"no labels folder at {folder}; pass --labels DIR")
    sets = load(folder)
    paths = _repo_paths(repo_args)
    baseline_path = folder / BASELINE
    baseline = json.loads(baseline_path.read_text()) if baseline_path.exists() else {}

    out: list[str] = [f"srcly eval: {len(sets)} label sets in {folder}", ""]
    report: dict = {"labels": str(folder), "sets": [], "failures": [], "skipped": []}
    totals: dict[str, RuleScore] = {}
    new_baseline: dict[str, dict[str, float | None]] = {}
    for (repo, commit), labels in sorted(sets.items()):
        source = paths.get(repo) or Path.home() / "Projects" / repo
        if not (source / ".git").exists():
            reason = f"{repo} @ {commit[:7]}: no checkout (pass --repo {repo}=PATH)"
            report["skipped"].append(reason)
            out += [f"## {repo} @ {commit[:7]}", "", f"Skipped: {reason}", ""]
            continue
        rules = sorted({l["rule"] for l in labels})
        data, linked = _findings(source, commit, rules)
        na = {r["rule"]: r["reason"] for r in data.get("rules", []) if r.get("count") is None}
        scores, lost_act, unlabelled = score(labels, data["findings"])
        key = f"{repo}@{commit}"
        base = baseline.get(key, {})
        new_baseline[key] = {rule: s.precision for rule, s in scores.items() if s.labelled}
        failures = [
            f"{repo} {l['rule']}: lost right-act {l['path']}:{l['line']} {l.get('symbol') or ''}".rstrip()
            for l in lost_act
        ]
        for rule, s in scores.items():
            was = base.get(rule)
            if s.labelled and was is not None and (s.precision is None or s.precision < was - 1e-9):
                failures.append(f"{repo} {rule}: precision {_pct(s.precision)} is below the baseline {_pct(was)}")
        for rule, s in scores.items():
            totals.setdefault(rule, RuleScore()).add(s)
        report["failures"] += failures
        report["sets"].append({
            "repo": repo, "commit": commit, "checkout": str(source), "labels": len(labels),
            "node_modules_linked": linked, "not_counted": na,
            "rules": {
                rule: {"hits": s.hits, "labelled": s.labelled, "reported": s.reported, "lost": s.lost,
                       "unlabelled": s.unlabelled, "precision": s.precision, "baseline": base.get(rule)}
                for rule, s in sorted(scores.items()) if s.labelled
            },
            "unlabelled": [f"{f['rule']} {f['path']}:{f['line']} {f['message']}" for f in unlabelled],
        })
        out += [f"## {repo} @ {commit[:7]}", "",
                f"{len(labels)} labels; findings run on a worktree of {source} ({linked} node_modules linked, dist folders copied)", ""]
        out += _table(scores, base, na)
        for rule, reason in sorted(na.items()):
            if rule in rules:
                out.append(f"\n{rule}: count N/A: {reason}")
        out += [""] + [f"- FAIL {f}" for f in failures] + ([""] if failures else [])

    if len(report["sets"]) > 1:
        out += ["## All repos", ""] + _table(totals, {}, {}) + [""]
    out.append(
        "precision = right-act / labelled hits still reported. "
        "Fails on a lost right-act hit or a precision below the baseline."
    )
    out.append(f"Result: {'FAIL, ' + str(len(report['failures'])) + ' problems' if report['failures'] else 'pass'}")

    if write_baseline:
        baseline.update(new_baseline)
        baseline_path.write_text(json.dumps(baseline, indent=2, sort_keys=True) + "\n")
        out.append(f"Wrote {baseline_path}")
    print(json.dumps(report, indent=2) if fmt == "json" else "\n".join(out))
    return 1 if report["failures"] else 0

