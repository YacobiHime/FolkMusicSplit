# FolkMusicSplit

郷土芸能の演奏録音・録画から、**唄・太鼓・笛・手平鉦**の音を分け、太鼓の打点（右の面・左の面・縁打ち）を書き起こして楽譜にする部品群です。
Web サイト（郷土芸能のデジタルアーカイブなど）へ組み込むための要素技術として置いています。画面やサーバーは持ちません。

- 鳴っていない楽器（笛の無い演目など）は自動で省きます。
- 太鼓の楽譜は、打楽器用の五線譜に**第3間＝右の面、第2間＝左の面**で書きます（縁打ちは書きません）。
- 設計と計画: [docs/design.md](docs/design.md)

> **状態: M1（4パートの分離）まで。** 太鼓の解析・楽譜化は M2〜M4 で実装します（[docs/design.md §9](docs/design.md)）。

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

### 予定

```bash
folkmusicsplit taiko DIR [--video INPUT.mp4 --face x,y,r --visible-face right]   # M2
folkmusicsplit score DIR [--reference ref.musicxml]   # M3・M4
```

終了コード: 0 成功 / 1 失敗 / 2 入力不正 / 3 GPU メモリ不足。

## 試験

```bash
uv run pytest
```

試験は合成の信号だけを使い、GPU・重み・音源なしで動きます。

## ライセンス

コードは [MIT](LICENSE)。モデル重みはそれぞれの配布元の条件に従います（[MODELS.md](MODELS.md)。ライセンス表記が無い・未確認のものを含みます）。
