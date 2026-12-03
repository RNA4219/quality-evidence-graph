"""GitHub Actions 用の入力照合と、凍結済み study.run の起動。"""
import argparse
import base64
import hashlib
import json
import lzma
import os
from pathlib import Path
from types import SimpleNamespace

from study import CASES, HERE, read, require, run


def sha256(raw):
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def prepare(evidence, ci):
    manifest = read(evidence / "manifest.frozen.json")
    config = manifest["evaluation"]["configuration"]
    for base, key in ((evidence, "selection_inputs"), (HERE, "candidate_sources")):
        for name, expected in config[key].items():
            require(sha256((base / name).read_bytes()) == expected, f"凍結入力の不一致: {name}")

    # 秘密値はこのステップの環境だけに渡す。値やソースはログ・成果物に含めない。
    packed = "".join(os.environ.pop(f"QEG_STAGE1_SRC_{i}") for i in range(1, 6))
    files = json.loads(lzma.decompress(base64.b64decode(packed, validate=True)))
    hashes = {name: sha256(source.encode("utf-8")) for name, source in files.items()}
    require(sha256(json.dumps(hashes, sort_keys=True).encode()) == manifest["identity"]["legacy"]["source_sha256"],
            "CIJev の固定版と一致しない")
    ci.mkdir(parents=True, exist_ok=False)
    for name, source in files.items():
        require(Path(name).name == name and (name.endswith(".py") or name == "general-pytest-policy.json"),
                "比較元のファイル名が不正")
        (ci / name).write_bytes(source.encode("utf-8"))
    print(f"CIJevの固定版{len(files)}ファイル、候補の実装、両PRの事前入力を照合済み")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "run"])
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--ci", required=True, type=Path)
    parser.add_argument("--repo", type=Path)
    parser.add_argument("--pr", choices=CASES)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.evidence.resolve(), args.ci.resolve())
    else:
        require(args.repo and args.pr and args.output, "対象PR、checkout、出力先が必要")
        run(SimpleNamespace(repo=args.repo.resolve(), evidence=args.evidence.resolve(), pr=args.pr,
                            output=args.output.resolve()), args.ci.resolve())
