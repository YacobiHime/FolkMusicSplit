# Web サイトへの組み込みガイド

この文書は、郷土芸能の音声・動画解析バックエンドとして `folkmusicsplit` を組み込む開発者向けの手順書です。  
外部のジョブワーカーは `folkmusicsplit.api`（Python API）または CLI（`folkmusicsplit`）のどちらかから呼び出せます。

---

## 1. インストール

Python 3.12 と `ffmpeg` / `ffprobe` が必要です。分離には NVIDIA GPU（CUDA 12.8）を推奨します。

### uv を使う場合

PyTorch の CUDA 12.8 版を取得するため、組み込む側の `pyproject.toml` に次のインデックス設定を入れます（本リポジトリの [pyproject.toml](../pyproject.toml) と同じ設定）。

```toml
[tool.uv.sources]
torch = { index = "pytorch-cu128" }
torchaudio = { index = "pytorch-cu128" }

[[tool.uv.index]]
name = "pytorch-cu128"
url = "https://download.pytorch.org/whl/cu128"
explicit = true
```

パッケージを追加します（`<コミットまたはタグ>` は固定したいリビジョンを指定してください）。

```bash
uv add "folkmusicsplit[separation,analysis,notation] @ git+https://github.com/YacobiHime/FolkMusicSplit.git@<コミットまたはタグ>"
```

### pip を使う場合

```bash
pip install torch==2.11.0 torchaudio==2.11.0 --index-url https://download.pytorch.org/whl/cu128
pip install "folkmusicsplit[separation,analysis,notation] @ git+https://github.com/YacobiHime/FolkMusicSplit.git@<コミットまたはタグ>"
```

---

## 2. モデル重みの配置

モデル重みはパッケージに含まれません。事前に取得し、環境変数 `FOLKMUSICSPLIT_MODEL_DIR` で場所を指定します。

```bash
export FOLKMUSICSPLIT_MODEL_DIR=/opt/folkmusicsplit/models
folkmusicsplit models fetch --model-dir "$FOLKMUSICSPLIT_MODEL_DIR"
folkmusicsplit models verify --model-dir "$FOLKMUSICSPLIT_MODEL_DIR"
```

- ワーカーコンテナ等へは**読み取り専用でマウント**して構いません（実行時に重みディレクトリへ書き込みません）。

---

## 3. 呼び出し方

### 3.1 Python API（`folkmusicsplit.api`）

組み込む側が import するのは `folkmusicsplit.api` だけです。

```python
from folkmusicsplit import api

def on_progress(ev: dict) -> None:
    # ev には step, status, fraction (0.0..1.0) が入る
    update_job_progress(ev["fraction"], ev["step"])

try:
    manifest = api.separate("input.mp4", "out/job1", progress=on_progress)
    if manifest["parts"]["taiko"]["kept"]:
        events = api.analyze_taiko(
            "out/job1",
            video="input.mp4",
            face="1334,640,290",
            visible_face="right",
            stick_side="left",
            progress=on_progress,
        )
        score = api.make_score("out/job1", reference="ref.musicxml", order="1-8,1-6,9-12", progress=on_progress)
    problems = api.validate("out/job1")
except api.InputError as e:
    mark_bad_input(str(e))
except api.GpuMemoryError as e:
    retry_or_fail_oom(str(e))
```

1 回で最後まで流す場合は `api.run_all(...)` を使えます（太鼓が鳴っていない演目では後の 2 段を自動で省略します）。

### 3.2 CLI をワーカーから呼ぶ

`--progress-json` を付けると標準出力に JSON Lines が出るため、1 行ずつ読んでジョブの進捗を更新できます。終了コード（`0` 成功、`1` 失敗、`2` 入力不正、`3` GPU メモリ不足）で分岐します。

```bash
folkmusicsplit all input.mp4 --out out/job1 \
  --face 1334,640,290 --visible-face right --stick-side left \
  --reference ref.musicxml --order "1-8,1-6,9-12" \
  --progress-json
```

---

## 4. Web アプリケーションでの典型的なジョブの流れ

映像から左右の面を判定するには、画面上で太鼓の面の円を指定してもらうのが確実です。

1. **アップロード & 分離**: 音声または動画を受け取り、`api.separate` を実行する。
2. **面の円指定 UI（動画ありの場合）**:
   - `api.extract_frame(video, "frame.png")`（または `folkmusicsplit frame VIDEO --out frame.png`）で代表フレーム 1 枚と元の幅・高さ（`width`, `height`）を取得する。
   - Web 画面に画像を縮小表示し、利用者に太鼓の面（円）をクリック/ドラッグで指定してもらう。
   - 画面上の座標を、返された元の `width` / `height` に換算して `x,y,r` を組み立て、見えている面が右か左か（`visible_face`）・バチの入る側（`stick_side`）と合わせて保存する。
   - **映像がない・面を指定しない場合**: `video=None, face=None` で `api.analyze_taiko` を呼べます（音だけで解析し、左右の精度が下がる旨を画面に表示してください）。
   - **映像を使えるのは、太鼓の面が見える向き（横・斜め）から撮った動画だけです。** 胴の側（正面）から撮った動画では、バチが面に当たる瞬間が胴に隠れて映らないため、映像なしとして解析してください。面の円を指定してもらう前に、撮り方を利用者に確かめる画面にするのがよいです。
3. **太鼓解析 & 楽譜化**: `api.analyze_taiko` →（参照 MusicXML があれば渡して）`api.make_score` を実行する。`api.validate(out_dir)` で出力 JSON を検証する。
4. **保存・配信**:
   - 利用者に見せる／保存する成果物: `manifest.json`、`stems/*.flac`、`events.json`、`score/*.pdf`・`*.mid`・`*.musicxml`・`compare.json`（詳細は [docs/contracts.md](contracts.md)）。
   - `work/` は中間・再開用の作業ディレクトリのため、ジョブ完了後の長期保存は不要です（`folkmusicsplit check` を使う場合のみ残してください）。

---

## 5. 計算資源と処理時間の目安

6 分程度の動画（1 曲）を RTX 4060 Ti 16GB で処理した実測の目安:

| 段階 | 処理時間 | GPU VRAM ピーク |
|---|---|---|
| 4 パート分離（`separate`） | 約 55 秒 | 約 2.4 GB |
| 太鼓の解析（`analyze_taiko`、動画あり） | 約 21 秒 | CPU |
| 楽譜化＋参照比較（`make_score`） | 約 1〜4 秒 | CPU |

- 分離モデルは GPU メモリを使うため、**1 ワーカーにつき同時に 1 件ずつ**実行してください（並列実行すると VRAM 不足の原因になります）。
- `device="cpu"` を指定すれば CPU だけでも動作しますが、分離には長時間を要します。

---

## 6. 権利とライセンス

- **コード**: MIT ライセンス（[LICENSE](../LICENSE)）。
- **モデル重み**: 各モデルのライセンス条件に従います（[MODELS.md](../MODELS.md)。配布元不明・ライセンス表記なしのモデルを含むため、商用利用や再配布時は必ず確認してください）。
- **入出力データ**: 分離された音声・採譜された MIDI / MusicXML / PDF の権利は、元の演奏録音・録画および参照楽譜の権利者に帰属します。特に参照楽譜は著作物である場合が多いため、Web 上での公開・再配布可否は保存会・作譜者の許諾に従ってください。

---

## 7. 今後の拡張予定

- 鉦（手平鉦）・笛・唄の書き起こし（M5、保留中）
- 動画からの太鼓の面の円の自動検出（ハフ変換等による初期候補提示）
- 複数台の太鼓が同時に鳴る録音への対応
