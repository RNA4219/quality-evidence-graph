"""freeze は親・先行ジョブのみを読む。run は凍結計画を照合し、4ワーカーで全件を完走する。"""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import perf_counter_ns

from qeg_plan import git, make_graph, parent_lines, priorities, promoted_order


HERE = Path(__file__).resolve().parent
CIJEV = "83938d3bd0430f625fac93e517b5e5bd6e4db495"
BASE = "5ef70112a1ff19c05324ff889dd30405b1002044"
CASES = {"2242": "e80befd76eccaa0e50bf97efc2f83ae2130955b5", "2216": "0c1aff2b92ce5d9408073a66fb59165d8c53c351"}
SEQUENCES = {"2242": ("general", "qeg", "qeg", "general"), "2216": ("qeg", "general", "general", "qeg")}


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()


def write(path, value):
    raw = encoded(value)
    path.write_bytes(gzip.compress(raw, mtime=0) if path.suffix == ".gz" else raw + b"\n")


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_trace(trace):
    workers = list(trace["workers"].values())
    require(len(workers) == 4, "4ワーカーの記録が必要")
    starts = sorted(x for w in workers for x in w["starts"])
    ids = [k for t, k in starts]
    require(all(w["baseline"] == workers[0]["baseline"] and w["plan"] == workers[0]["plan"] for w in workers),
            "ワーカーの計画が不一致")
    require(len(ids) == len(set(ids)) == len(workers[0]["plan"])
            and set(ids) == set(trace["seconds"]) == set(workers[0]["plan"])
            and set(trace["failures"]).issubset(ids), "全件の一意な開始・結果が必要")
    return starts, workers[0]


def freeze(args, ci):
    from precision_first_plan import plan
    from variable_selection import Policy

    parent = read(args.parent_trace)
    _, worker = check_trace(parent)
    require(not parent["failures"], "親レーンが失敗")
    history = {}
    for path in args.history:
        trace = read(path)
        check_trace(trace)
        for k, seconds in trace["seconds"].items():
            h = history.setdefault(k, dict(failures=0, seen=0, total_seconds=0))
            h["seen"] += 1
            h["failures"] += int(k in trace["failures"])
            h["total_seconds"] += seconds
    policy = Policy(**read(ci / "general-pytest-policy.json"))
    lines = parent_lines(args.coverage, args.repo, ["src/jinja2/compiler.py"])
    args.evidence.mkdir(parents=True, exist_ok=True)
    write(args.evidence / "parent-lines.json.gz", dict(revision=BASE, lines=lines))
    for pr, sha in CASES.items():
        folder = args.evidence / pr
        folder.mkdir(parents=True, exist_ok=True)
        require(git(args.repo, "merge-base", BASE, sha) == BASE, "親SHA不一致")
        paths = git(args.repo, "diff", "--name-only", BASE, sha).splitlines()
        require(paths == ["src/jinja2/compiler.py"], "対象外の差分")
        context = dict(revision=sha, base=BASE, changed_paths=paths, stage_rate_history=history)
        write(folder / "context.json.gz", context)
        graph = make_graph(args.repo, BASE, sha, lines, paths)
        scores = priorities(graph, paths)
        selection = plan(worker["baseline"], paths, sha, policy, stage_rate_order=True, stage_rate_history=history)
        before = selection["initial"] + selection["remaining"]
        after = promoted_order(before, scores)
        write(folder / "graph.json.gz", graph)
        write(folder / "plan.json.gz", dict(baseline=before, qeg=after, scores=scores, graph_sha256=digest(graph)))
        print(pr, len(before), len(scores), flush=True)


def run(args, ci):
    pr = args.pr
    folder = args.evidence / pr
    sha = CASES[pr]
    require(git(args.repo, "rev-parse", "HEAD") == sha and not git(args.repo, "status", "--porcelain", "--untracked-files=no"),
            "指定PRのクリーンなcheckoutが必要")
    frozen = read(folder / "plan.json.gz")
    context = read(folder / "context.json.gz")
    require(context["revision"] == sha and context["base"] == BASE, "コンテキストSHA不一致")
    with tempfile.TemporaryDirectory(prefix="qeg-study-") as tmp:
        work = Path(tmp)
        context_path = work / "context.json"
        write(context_path, context)
        command = [sys.executable, str(ci / "run_pytest_stages.py"), "--general", "--context", str(context_path),
                   "--", "-n", "4", "--dist=load", "-q", "--tb=line", "-p", "qeg_observe", "-p", "pytest_ci_first_failure"]
        for i, arm in enumerate(SEQUENCES[pr], 1):
            trace_path = work / f"trace-{i}.json"
            env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(HERE), str(args.repo / "src")]), QEG_TRACE=str(trace_path))
            env.pop("QEG_SCORES", None)
            start = perf_counter_ns()
            if arm == "qeg":
                coverage = read(args.evidence / "parent-lines.json.gz")
                require(coverage["revision"] == BASE, "カバレッジの親が不一致")
                graph = make_graph(args.repo, BASE, sha, coverage["lines"], context["changed_paths"])
                scorefile = work / "scores.json"
                write(scorefile, priorities(graph, context["changed_paths"]))
                env["QEG_SCORES"] = str(scorefile)
            prepared = perf_counter_ns()
            result = subprocess.run(command, cwd=args.repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            end = perf_counter_ns()
            if result.returncode not in (0, 1):
                raise RuntimeError(result.stdout.decode(errors="replace")[-3500:])
            trace = read(trace_path)
            starts, worker = check_trace(trace)
            require(result.returncode == int(bool(trace["failures"])), "pytest成否の不一致")
            require(worker["baseline"] == frozen["baseline"] and worker["plan"] == frozen["qeg" if arm == "qeg" else "baseline"],
                    "実行順が事前計画と不一致")
            if arm == "qeg":
                require(digest(graph) == frozen["graph_sha256"], "実行時グラフが凍結入力と不一致")
            ids = [case for _, case in starts]
            failures = trace["failures"]
            summary = dict(pr=pr, trial=i, arm=arm, completed=len(ids), roster_sha256=digest(sorted(ids)),
                           failures=sorted(failures), first8=ids[:8], hits=sorted(set(ids[:8]) & failures.keys()),
                           first_failure_rank=min((ids.index(k) + 1 for k in failures), default=None),
                           first_seconds=(min(failures.values()) - start) / 1e9 if failures else None,
                           startup_seconds=(starts[0][0] - start) / 1e9,
                           prepare_seconds=(prepared - start) / 1e9, wall_seconds=(end - start) / 1e9)
            args.output.mkdir(parents=True, exist_ok=True)
            write(args.output / f"{pr}-{i}.json.gz", dict(summary=summary, starts=ids,
                  seconds=trace["seconds"], notice_lines=[s for s in result.stdout.decode(errors="replace").splitlines()
                                                        if s.startswith("ci-first-failure ")]))
            print(pr, i, arm, len(ids), len(failures), len(summary["hits"]), summary["first_seconds"], summary["wall_seconds"], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["freeze", "run"])
    for arg in ("repo", "cijev", "evidence"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--coverage", type=Path)
    parser.add_argument("--parent-trace", type=Path)
    parser.add_argument("--history", type=Path, nargs="+")
    parser.add_argument("--pr", choices=CASES)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    args.repo = args.repo.resolve()
    ci = args.cijev.resolve() / "ci-test-priority"
    require(git(ci, "rev-parse", "HEAD") == CIJEV and not git(ci, "diff", "HEAD", "--", "."), "比較元が不一致")
    sys.path.insert(0, str(ci))
    if args.action == "freeze":
        freeze(args, ci)
    else:
        run(args, ci)


if __name__ == "__main__":
    main()
