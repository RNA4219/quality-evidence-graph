"""全件と成否を照合し、実行記録と同じ PR・テスト秒を使った4キュー再生を別々に集計する。"""
import argparse
import json
from pathlib import Path
from statistics import mean
import sys

from study import CASES, CIJEV, SEQUENCES, git, read, require


def summarize(evidence, runs, cijev, lane):
    require(git(cijev, "rev-parse", "HEAD") == CIJEV, "再生モデルの版が不一致")
    sys.path.insert(0, str(cijev / "experiments/test-order/general-final"))
    from replay_playwright import replay, spread_stage_front

    report = dict(lane=lane, cases={})
    for pr, sha in CASES.items():
        rows = [read(runs / f"{pr}-{i}.json.gz") for i in range(1, 5)]
        summaries = [r["summary"] for r in rows]
        require([s["arm"] for s in summaries] == list(SEQUENCES[pr]), "交差順が不一致")
        base = summaries[0]
        require(bool(base["failures"]) == (pr == "2242"), "上流CIのPR単位成否と不一致")
        require(all(s["completed"] == base["completed"] and s["roster_sha256"] == base["roster_sha256"]
                    and s["failures"] == base["failures"] for s in summaries), "完走集合または失敗集合が不一致")
        require(all(bool(r["notice_lines"]) == bool(base["failures"]) for r in rows), "初報欠落")
        plan = read(evidence / pr / "plan.json.gz")
        graph = read(evidence / pr / "graph.json.gz")
        by_id = {n["id"]: n for n in graph["nodes"]}
        reasons = []
        for pos in (1, 3):
            case = plan["qeg"][pos]
            links = [e for e in graph["edges"] if e["kind"] == "requires_test"
                     and by_id[e["to"]]["executionIdentity"]["caseId"] == case]
            reasons.append(dict(id=case, general_rank=plan["baseline"].index(case)+1, qeg_rank=pos+1,
                                score=plan["scores"].get(case, 0),
                                risk_hunks=[by_id[e["from"]]["title"] for e in links]))
        replays = []
        extra = mean(s["prepare_seconds"] for s in summaries if s["arm"] == "qeg")
        for row in rows:
            s = row["summary"]
            if s["arm"] != "general":
                continue
            actual = {k: (k in s["failures"], seconds * 1000) for k, seconds in row["seconds"].items()}
            chunk = max(2, len(actual) // 16)
            for arm, order in (("general", plan["baseline"]), ("qeg", plan["qeg"])):
                require(len(order) == len(actual) and set(order) == set(actual), "再生のテスト集合が不一致")
                packed = spread_stage_front(order, 4, chunk)
                simulated = replay(packed, chunk, actual, s["startup_seconds"] + (extra if arm == "qeg" else 0))
                replays.append(dict(source_trial=s["trial"], arm=arm, **simulated))
        case_report = dict(sha=sha, completed=base["completed"], failures=base["failures"],
                           reasons=reasons, observed=summaries, replay=replays, means={})
        for arm in ("general", "qeg"):
            obs = [s for s in summaries if s["arm"] == arm]
            sim = [r for r in replays if r["arm"] == arm]
            case_report["means"][arm] = dict(hits=mean(len(s["hits"]) for s in obs),
                first=mean(s["first_seconds"] for s in obs) if base["failures"] else None,
                wall=mean(s["wall_seconds"] for s in obs), replay_hits=mean(r["hits"] for r in sim),
                replay_first=mean(r["first"] for r in sim) if base["failures"] else None,
                replay_wall=mean(r["wall"] for r in sim))
        report["cases"][pr] = case_report
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("evidence", "runs", "cijev", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--lane", required=True)
    args = parser.parse_args()
    result = summarize(args.evidence, args.runs, args.cijev, args.lane)
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    for pr, case in result["cases"].items():
        print(pr, case["means"])
