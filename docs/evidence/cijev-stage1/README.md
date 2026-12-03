# QEGでCIJevの失敗を先に見つけられるか

GitHub ActionsでJinjaの失敗PRを全件実行したところ、先頭8件で拾えた失敗はCIJevの履歴順・QEGともに **0/6件** だった。QEGの平均初報は **0.435秒早く**、成功PRの完走は平均 **0.694秒長く** なった。先頭8件の捕捉は増えず、第1段階ではCIJevの既定順を維持する。[QEGの実CI](https://github.com/RNA4219/quality-evidence-graph/actions/runs/47143678252)

## 4ワーカーでの結果

| 測定方法 | 先頭8件で捕捉した失敗ID（履歴順 → QEG） | 失敗PRの平均初報 | 成功PRの平均完走 | 成功時の追加秒数 |
|---|---|---|---|---:|
| GitHub Actions実CI（Windows Server 2022） | 0/6 → 0/6 | 2.240秒 → 1.805秒 | 3.443秒 → 4.137秒 | +0.694秒 |
| Windowsローカルで実際にpytestを全件実行 | 0/6 → 0/6 | 14.40秒 → 11.11秒 | 25.03秒 → 27.00秒 | +1.97秒 |
| ローカル測定のテスト秒を使った4ワーカー履歴再生 | 0/6 → 0/6 | 14.32秒 → 15.00秒 | 22.08秒 → 22.74秒 | +0.66秒 |

各PRのテストは911件。各方式を2回ずつ交差実行した。分母の6は失敗PRで観測した異なる失敗IDの数で、反復ごとに同じ6件が落ちた。実測の「先頭8件」は4ワーカーが実際に開始した時刻で決めた。初報は比較コマンド起動からコントローラーが最初の失敗報告を受けるまで、成功時の完走はコマンド終了まで。両方式で完走したID集合、失敗集合、全件数が一致し、各失敗試行で即時通知行を確認した。[試行別の時刻・先頭8件・選定理由](results.json)

GitHub Actionsでは、PRごとに同じランナーで4試行を実行した。#2242 の初報は実行順に履歴順2.800秒、QEG 1.789秒、QEG 1.821秒、履歴順1.679秒。最初の失敗IDの実開始順位はそれぞれ44・49・50・43位だった。平均初報差0.435秒のうち0.429秒は最初のテストが始まるまでの差で、開始後から初報までは履歴順0.117秒、QEG 0.111秒だった。各方式2回の実測では、順位変更が初報短縮に寄与したと判断する根拠は足りない。[失敗PRの実CIジョブ](https://github.com/RNA4219/quality-evidence-graph/actions/runs/47143678252/job/144385742676)

#2216 の完走は実行順にQEG 4.711秒、履歴順3.444秒、履歴順3.441秒、QEG 3.563秒。4回とも911件すべてが通過した。QEGのグラフ読込・構築・採点は平均0.116秒で、比較表の完走時間に含まれる。[成功PRの実CIジョブ](https://github.com/RNA4219/quality-evidence-graph/actions/runs/47143678252/job/144385743449)

RanD・R-ASI向けの実CI記録は `actions/results.json` の `cases.<PR>.observed` に収めた。全8試行で凍結済みの911件を完走し、失敗ID集合もローカルと一致した。2つのActions成果物はダウンロード時のSHA-256をGitHubの記録と照合した。[実CIの試行別記録](actions/results.json)・[ジョブと成果物のハッシュ](actions/run.json)・[完走検証と差分秒数](actions/manifest.completed.json)

ローカルでは、失敗PRの平均初報差3.29秒のうち、3.25秒は最初のテストが始まるまでの差だった。開始後から初報までの平均は履歴順0.30秒、QEG 0.26秒だった。

Jinja上流のWindowsジョブでも #2242 が失敗し、#2216 が成功した。当時の個別テストログは保存期限を過ぎている。上記の失敗6件はQEGの実CIとローカルで観測した。[上流の失敗ジョブ](https://github.com/pallets/jinja/actions/runs/32722017307/job/97415246800)・[上流の成功ジョブ](https://github.com/pallets/jinja/actions/runs/29306827362/job/87001748599)

**履歴再生**は、履歴順を2回実行して得た各テストのsetup・call・teardownの合計秒と成否を、同じ反復の両方式に与えた。CIJevの4キュー再生器に同じ起動時間を与え、QEG側には実測したグラフ読込・構築・採点の平均秒を足した。再生の初報は失敗テストがモデル上で完了した時刻。ワーカープロセスの起動揺れ、個別の通知配送、ワーカー側の追加処理時間は再生対象外。[再生と全件照合のコード](../../../tools/cijev-stage1/summarize.py)

## 実行前にどう候補を選んだか

QEGの既存CLIは `build-graph <target-dir>` でグラフを生成し、`place-tests <target-dir>` でテスト配置を決める。今回の実験入口はQEG側の `tools/cijev-stage1/study.py freeze|run`。CIJevのpytest IDをQEGの `test.executionIdentity.caseId` として保存した。

「依存先だけが変わった」は、既存テストが呼ぶ実装のみを変えた場合として評価した。両PRは親が `5ef70112` で、差分は `src/jinja2/compiler.py` だけ。成功対照には、同じ親・同じ変更ファイルを持つ別PRを選んだ。CIJevの固定版にある `ci-test-priority` と `experiments` の記録を検索し、対象SHA・run IDの一致は圧縮29ファイルを含めて0件だった。Jinjaには事前調査の登録があったが、同台帳の評価記録は空。対象PRの上流ジョブの成否は標本選びにだけ使った。[失敗PRの差分](https://github.com/pallets/jinja/compare/5ef70112a1ff19c05324ff889dd30405b1002044...e80befd76eccaa0e50bf97efc2f83ae2130955b5)・[成功PRの差分](https://github.com/pallets/jinja/compare/5ef70112a1ff19c05324ff889dd30405b1002044...0c1aff2b92ce5d9408073a66fb59165d8c53c351)

1. 両PRより古い2コミットを同じWindows・pytestレーンで先に実行し、ID別の失敗回数と累積秒数をCIJevの `stage_rate_history` にした。うち一方で既存の3件が失敗した。これは当時のコードから今回再構成した履歴。親コミットでは `pytest-cov --cov-context=test` で911件の通過と各テストの実行行を記録した。親の計測は42.27秒で、両PRで共用した。この前処理はPRごとの追加秒数から除いた。[入力の出所と環境](inputs.json)
2. 親からPRへの差分の各hunkを「変更した実装の挙動が変わる」というリスクとしてQEGの `risk` に対応させた。親のcallフェーズで旧行を実行したテストだけに `requires_test` を張り、リスクと `changed_code` は `touches` で結んだ。各辺には親のファイル・行・SHAを持たせた。親に実行行がない純追加hunkにはリンクを推定しない。グラフはこのPoCで作成した部分グラフ。QEG既存のbundleスキーマと `enrichTestCoverage` で全候補の対応を確認した。
3. 各テストの点数は「対応するリスクごとのテスト数の逆数」の和。履歴首位を保持し、2位と4位だけに上位候補を入れる。同点はCIJev順。計画とグラフを対象PRのテスト実行前に固定し、実際の4ワーカーすべての計画と照合した。[凍結条件・入力ハッシュ](manifest.frozen.json)・[候補選定の実装](../../../tools/cijev-stage1/qeg_plan.py)

| PR | QEGの選択とその理由 | 実行後に分かったこと |
|---|---|---|
| #2242 | 親の1673行を通ったのは `test_volatile_scoping` だけで、履歴284位から2位へ。1669行には347件が対応し、その中の同点候補 `test_indent` が4位に入った。 | 失敗した6件はすべて347件側に含まれた。最初の失敗2件の計画順位は180・181位から181・182位へ。実際の最初の失敗IDの開始順位は履歴順60・50位、QEG65・40位だった。 |
| #2216 | 親の1861行からの4行に対応したのは2件。`test_strict_undefined` を73位から2位へ、`test_short_conditional_expression` を599位から4位へ。 | 全試行で911件が通過した。グラフ読込・構築・採点はQEGの2試行で0.50秒、0.78秒だった。 |

RanD・R-ASIがこの結果を使うときは「失敗6件へつながる辺を取得できたか」と「その6件を先頭8件で実行できたか」を別々に評価できる。前者は6/6、後者は0/6。リスクごとの候補数と同点順位も残している。同じ2 PRを使って後から順位規則を変えた場合、この2 PRは以後の開発用標本に数える。[失敗PRのグラフ](2242/graph.json.gz)・[事前の全順位と点数](2242/plan.json.gz)・[成功PRのグラフ](2216/graph.json.gz)

## 再実行

実CIでは、親カバレッジと2つのPRの事前順位をローカル測定と共有した。非公開のCIJevから取得した74ファイルは一時的なActions入力で渡し、凍結時のソースハッシュと一致したことを確認してから実行した。実CIと同じ記録を再集計する場合は、下の集計コマンドの `--runs` にこのディレクトリの `actions` を指定する。[実CIの測定条件](actions/manifest.frozen.json)・[測定に使ったworkflow](https://github.com/RNA4219/quality-evidence-graph/blob/0599541c0f8fc6c46407725ff374da8ceafb4541/.github/workflows/qeg-cijev-stage1.yml)

基準は `RNA4219/jev-local-ci@83938d3bd0430f625fac93e517b5e5bd6e4db495` の `ci-test-priority/run_pytest_stages.py --general`。両方式とも `-n 4 --dist=load`、同じコンテキスト・観測プラグイン・1セッションで全件を実行する。使用したPythonとパッケージ版は `inputs.json` に記録した。Jinjaの専用チェックアウトを対象SHAに合わせ、同じ依存パッケージを用意した環境で次を実行する。[比較元のマージPR](https://github.com/RNA4219/jev-local-ci/pull/7)

```powershell
# QEGルートで、$jinja、$cijev、$out に専用チェックアウトと新しい出力先を設定する。
$ev = (Resolve-Path docs/evidence/cijev-stage1).Path
git -C $jinja switch --detach e80befd76eccaa0e50bf97efc2f83ae2130955b5
python tools/cijev-stage1/study.py run --repo $jinja --cijev $cijev --evidence $ev --pr 2242 --output $out
git -C $jinja switch --detach 0c1aff2b92ce5d9408073a66fb59165d8c53c351
python tools/cijev-stage1/study.py run --repo $jinja --cijev $cijev --evidence $ev --pr 2216 --output $out
python tools/cijev-stage1/summarize.py --evidence $ev --runs $out --cijev $cijev --lane local --out "$out/results.json"
```

親の行データと2 PRのコンテキストは同梱した。元の測定を再集計するには `--runs` にこのディレクトリの `local` を指定する。生の各試行には全開始順、テスト別秒数、失敗集合、通知行を収録した。[試行別の記録](local)
