# FolkMusicSplit

郷土芸能の演奏録音・録画から、**唄・太鼓・笛・手平鉦**の音を分け、太鼓の打点（右の面・左の面・縁打ち）を書き起こして楽譜にする部品群です。
Web サイト（郷土芸能のデジタルアーカイブなど）へ組み込むための要素技術として置いています。画面やサーバーは持ちません。

- 鳴っていない楽器（笛の無い演目など）は自動で省きます。
- 太鼓の楽譜は、打楽器用の五線譜に**第3間＝右の面、第2間＝左の面**で書きます（縁打ちは書きません）。
- 設計と計画: [docs/design.md](docs/design.md)

> **状態: M6（組み込み準備）まで。** 安定した Python API・JSON Schema・`frame`・組み込み手順書・`--order` 対応を実装しました（M5 鉦・笛・唄の書き起こしは正解データ到着まで保留、[docs/design.md §9](docs/design.md)）。

## 準備

Linux、Python 3.12、[uv](https://docs.astral.sh/uv/)、ffmpeg。分離には NVIDIA GPU（VRAM 8GB 以上を推奨）。

```bash
git clone https://github.com/YacobiHime/FolkMusicSplit.git
cd FolkMusicSplit
uv sync                                   # 基本（カタログ・モデル管理・CLI）
uv sync --extra separation --extra analysis --extra notation   # 全部（torch は CUDA 12.8 版）
```

### モデル重み

重みは Git に入れていません。`models/` に取得し、[MODELS.md](MODELS.md) と [SHA256SUMS.txt](SHA256SUMS.txt) の sha256 で照合します。

```bash
scripts/fetch-models.sh                              # 配布元（pymss のカタログ）から取得
scripts/fetch-models.sh ~/music_split_server/models  # 既存の置き場所から読み取り専用でコピー
uv run folkmusicsplit models verify                  # 照合だけ
```

置き場所は環境変数 `FOLKMUSICSPLIT_MODEL_DIR` で変えられます。

## 使い方

### 分離（M1）

```bash
uv run folkmusicsplit separate INPUT --out DIR              # 鳴っていないパートは自動で省く
uv run folkmusicsplit separate INPUT --out DIR --ensemble uta,taiko,kane   # 編成を指定（判定しない）
uv run folkmusicsplit check DIR                             # 出力の検証
```

- 入力は ffmpeg で読める音声・動画。`--progress-json` で進捗を JSON Lines で出す（Web のジョブから読む用）。
- 途中で止まっても、同じコマンドで続きから再開する（`--force` で全部やり直し）。
- 出力:

```text
DIR/
├── manifest.json          使ったモデル（sha256・ライセンス）、判定の値と結果、各ステップの時間・VRAM
├── stems/<part>.flac      鳴っていたパートだけ（uta / taiko / fue / kane、PCM16）
└── work/                  original.wav、rest.wav（どのパートにも入らなかった音と省いたパート）、途中の音
```

鳴っていたパート + `work/rest.wav` = 原曲（`check` で差が −60 dB 以下であることを確かめる）。

| 録音 | 残したパート | 省いたパート |
|---|---|---|
| 二子鬼剣舞（18分） | 唄・太鼓・笛・手平鉦 | なし |
| 萩荘鶏舞（6分） | 唄・太鼓 | 笛・手平鉦 |

### 太鼓の解析（M2・M6）

```bash
uv run folkmusicsplit frame INPUT.mp4 --out frame.png              # 面の円を指定するための 1 コマを書き出し（幅・高さ等を JSON 出力）
uv run folkmusicsplit taiko DIR                                   # 音だけ（左右の精度は低い）
uv run folkmusicsplit taiko DIR --video INPUT.mp4 --face 1334,640,290 --visible-face right --stick-side left
```

- `DIR` は separate の出力フォルダ。`stems/taiko.flac` を読む。
- 打点を16分音符のグリッドに当てはめ、**縁打ち**（録音ごとに音量を2群に分けて判定）と、**右の面・左の面**に分ける。
- 動画があるときは、カメラに見えている面の円（`--face x,y,r`、元の動画の画素）と、その面が右か左か（`--visible-face`）、バチが入ってくる側（`--stick-side`）を指定する。打点の瞬間に見えている面にバチが当たっていれば見えている面、なければ裏側の面とする。どちらとも言えない打点は、確実に判定できた打点で学習した音の分類器で決める。音と映像のずれは自動で合わせる。
- 動画があるときは、音の検出で落ちた裏側の面の弱い打点を補う（`"recovered": true`。楽譜では括弧付きにする予定）。
- 出力: `events.json`（拍の時刻、打点ごとの時刻・16分のグリッド番号・種類・強さ・信頼度・根拠）と、面ごとの音 `stems/taiko_{right,left,rim}.flac`（打点の時刻で切り分けたもの。足すと太鼓の音に戻る）。

萩荘鶏舞（6分、動画あり、21秒）: 右の面 579・左の面 187・縁打ち 284・補正 40。参照楽譜と比べて、位置も左右も楽譜どおりの音 91.1%、左右の一致 96.5%（比べ方は M4 で入れる）。

### 楽譜化・一括実行（M3・M4・M6）

```bash
uv run folkmusicsplit score DIR [--title 題名] [--reference ref.musicxml] [--order "1-8,1-6,9-12"]
uv run folkmusicsplit all INPUT --out DIR [--video INPUT.mp4 --face x,y,r --visible-face right --stick-side left] [--reference ref.musicxml] [--order "1-8,1-6,9-12"]
```

- `score` は `DIR/events.json` を読み込み、`DIR/score/taiko.mid`・`taiko.musicxml`・`taiko.pdf`（A4、打楽器用五線譜、右＝第3間・左＝第2間・符尾上向き・縁打ち省略・補正打点は括弧付き、段頭に時刻）を出力する。
- `--reference` に参照楽譜の MusicXML を渡すと、繰り返し・括弧・D.S.・D.C.・Coda を展開して演奏の拍列と対応付け（`--order` で演奏順を明示することも可能）、追加で以下を出力する:
  - `DIR/score/compare.json` — 対応付け結果・全体/練習記号別・補正あり/なしの一致率
  - `DIR/score/compare.pdf` — 演奏順の 2 段比較（上＝楽譜、下＝演奏。赤＝楽譜にない、橙＝左右違い、青＝演奏なし）
  - `DIR/score/taiko_score_format.{musicxml,pdf}` — 参照楽譜と同じ体裁の採譜（`*N通り`・`（演奏なし）`・演奏のみ区間付き）
  - `DIR/score/compare_score_format.pdf` — 参照楽譜と同じ体裁の 2 段比較
- `all` は `separate` → `taiko` → `score` を続けて実行する（太鼓が鳴っていない編成では解析・楽譜化を省いて終了コード 0 で終える）。

萩荘鶏舞（6分）: M3 の書き出し 154小節・A4 4ページ（1.2秒）、MIDI の打点数は `events.json` と完全一致（右 579・左 187・縁打ち 284・補正 40）。M4 の参照比較（4.2秒）: 自動展開で補正あり **楽譜どおり 89.4%・左右一致 95.3%・再現率 93.8%・適合率 96.0%**（補正なし 86.4%・90.9%）、`--order` 明示で **楽譜どおり 89.8%・左右一致 95.3%・再現率 94.3%・適合率 95.6%**。

### Web サイトへの組み込み（Python API / 契約）

- Python からは `from folkmusicsplit import api`（`separate`, `analyze_taiko`, `make_score`, `run_all`, `extract_frame`, `validate`、例外 `InputError` / `GpuMemoryError`）を利用できます。
- 組み込みの手順: [docs/integration.md](docs/integration.md)
- 出力の契約と JSON Schema: [docs/contracts.md](docs/contracts.md) / [schemas/](schemas/)

終了コード: 0 成功 / 1 失敗 / 2 入力不正 / 3 GPU メモリ不足。

## 試験

```bash
uv run pytest
```

試験は合成の信号だけを使い、GPU・重み・音源なしで動きます。

## ライセンス

コードは [MIT](LICENSE)。モデル重みはそれぞれの配布元の条件に従います（[MODELS.md](MODELS.md)。ライセンス表記が無い・未確認のものを含みます）。
