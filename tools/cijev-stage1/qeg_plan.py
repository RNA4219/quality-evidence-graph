"""親の行カバレッジから、変更 hunk と既存テストの対応を QEG のグラフにする。"""
import hashlib
import re
import subprocess
from collections import defaultdict
from pathlib import Path

def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args]).decode("utf-8").strip()


def stable(kind, key):
    return "qeg:" + kind + ":" + hashlib.sha256(key.encode()).hexdigest()[:24]


def traces(path, revision, line=None):
    ref = dict(id=stable("source", f"{revision}:{path}:{line}"), path=path, revision=revision)
    if line is not None:
        ref["startLine"] = line
    return dict(sourceRefs=[ref], assumptions=[], confidence="medium")


def parent_lines(db, measured_root, paths):
    from coverage import CoverageData

    data = CoverageData(basename=str(db))
    data.read()
    measured = {Path(p).resolve(): p for p in data.measured_files()}
    lines = {}
    for path in paths:
        filename = measured.get((measured_root / path).resolve())
        if filename is None:
            continue
        lines[path] = {str(n): sorted(c[:-4] for c in contexts if c.endswith("|run"))
                       for n, contexts in data.contexts_by_lineno(filename).items()}
    return lines


def make_graph(repo, base, head, lines, paths):
    nodes, edges = {}, []

    def node(kind, key, trace, **fields):
        ident = stable(kind, key)
        nodes[ident] = dict(id=ident, kind=kind, title=key, traceability=trace, sourceArtifactIds=[], **fields)
        return ident

    def edge(kind, source, target, trace):
        edges.append(dict(id=stable(kind, source + "/" + target), kind=kind,
                          **{"from": source, "to": target}, traceability=trace))

    for path in paths:
        if path not in lines:
            continue
        contexts = lines[path]
        diff = git(repo, "diff", "--no-ext-diff", "--no-renames", "--unified=0", base, head, "--", path)
        change = node("changed_code", path, traces(path, head), path=path, symbols=[], hunks=[], blastRadius=0)
        for start, count in re.findall(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@", diff, re.M):
            old_start, length = int(start), int(count or 1)
            if length == 0:  # 追加行には親での実行証拠がない。
                continue
            trace = traces(path, base, old_start)
            risk = node("risk", f"{path}:{old_start}+{length}", trace, priority="P2", severity="medium",
                        likelihood=0.5, businessImpact=0, complianceCriticality=0, evidenceGap=0, novelty=0)
            nodes[change]["hunks"].extend(trace["sourceRefs"])
            edge("touches", risk, change, trace)
            witnesses = {}
            for line in range(old_start, old_start + length):
                for test in contexts.get(str(line), []):
                    witnesses.setdefault(test, line)
            for case, line in sorted(witnesses.items()):
                case_trace = traces(case.split("::")[0], base)
                test = node("test", case, case_trace, existing=True, layer="unit", testExecutionMode="real",
                            executionIdentity=dict(producer="pytest", projectId="pallets/jinja", featureId="suite", caseId=case))
                edge("requires_test", risk, test, traces(path, base, line))
    return dict(metadata=dict(qegVersion="0.2", profile="standard", runId=stable("run", head),
                              createdAt=git(repo, "show", "-s", "--format=%cI", head),
                              baseRef=base, headRef=head, inputArtifacts=[]),
                nodes=list(nodes.values()), edges=edges,
                completeness=dict(partial=True, parserFailures=[], unsupportedClaims=[]))


def priorities(graph, changed_paths):
    """touches と requires_test のみをたどる。今回の成否・実行証跡は入力しない。"""
    nodes = {n["id"]: n for n in graph["nodes"]}
    changed = {n["id"] for n in nodes.values() if n["kind"] == "changed_code" and n["path"] in changed_paths}
    risks = {e["from"] for e in graph["edges"] if e["kind"] == "touches" and e["to"] in changed}
    tests = defaultdict(set)
    for e in graph["edges"]:
        if e["kind"] != "requires_test" or e["from"] not in risks:
            continue
        t = nodes[e["to"]]
        if t["kind"] == "test" and t["testExecutionMode"] == "real" and t["existing"] and not t.get("deleted"):
            tests[e["from"]].add(t["executionIdentity"]["caseId"])
    scores = defaultdict(float)
    for members in tests.values():
        for test in members:
            scores[test] += 1 / len(members)
    return dict(scores)


def promoted_order(baseline, scores):
    candidates = [key for key in baseline if scores.get(key, 0) > 0]
    candidates.sort(key=scores.__getitem__, reverse=True)  # 同点は --general の順。
    # 履歴首位を保護し、2位・4位に各1件。既に十分早い候補は後退させない。
    order = list(baseline)
    used = set(order[:1])
    for slot in (1, 3):
        candidate = next((k for k in candidates if k not in used and k not in order[:slot]), None)
        if candidate is None:
            break
        order.remove(candidate)
        order.insert(slot, candidate)
        used.add(candidate)
    return order
