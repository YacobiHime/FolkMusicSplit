# 出力の契約（ファイル構成・JSON Schema・進捗・終了コード）

Web サイトやジョブワーカーが `folkmusicsplit` の出力を読み取るための仕様です。  
JSON Schema（Draft 2020-12）は [schemas/](../schemas/) に置き、`folkmusicsplit.api.validate(out_dir)` で検証できます。

---

## 1. 出力フォルダ構成

各ステップを実行すると、出力フォルダ `DIR` に次のファイルが作られます。

```text
DIR/
├── manifest.json                         # [separate] 検出結果・使用モデル・時間・VRAM
├── stems/
│   ├── uta.flac                          # [separate] 鳴っていたパートのみ（PCM16）
│   ├── taiko.flac
│   ├── fue.flac
│   ├── kane.flac
│   ├── taiko_right.flac                  # [taiko] 面ごとの切り分け音（足すと taiko.flac に戻る）
│   ├── taiko_left.flac
│   └── taiko_rim.flac
├── events.json                           # [taiko] 拍時刻・テンポ・打点一覧・カウント
├── score/
│   ├── taiko.mid                         # [score] 2トラック MIDI（1=右/左、2=縁打ち）
│   ├── taiko.musicxml                    # [score] 打楽器用五線譜（右=C5、左=A4）
│   ├── taiko.pdf                         # [score] A4 採譜 PDF
│   ├── compare.json                      # [score --reference] 対応付け結果と一致率
│   ├── compare.pdf                       # [score --reference] 演奏順 2段比較 PDF
│   ├── taiko_score_format.musicxml       # [score --reference] 参照楽譜体裁の MusicXML
│   ├── taiko_score_format.pdf            # [score --reference] 参照楽譜体裁の採譜 PDF
│   └── compare_score_format.pdf          # [score --reference] 参照楽譜体裁の 2段比較 PDF
└── work/                                 # [separate] 中間・再開用ファイル（original.wav, rest.wav 等）
```

- `work/` は中間ファイルです（`check` コマンドが `work/original.wav` と `work/rest.wav` を使うほか、途中再開に利用します）。

---

## 2. `schema` 版番号の決まり

すべての JSON の先頭には `"schema": "folkmusicsplit.<種別>/<版>"` が入ります。

- 互換性を保つ追加（任意フィールドの追加など）は同じ `/1` のまま更新します。
- 必須項目の削除・型変更・意味の変更など、呼び出し側の破壊的変更を行う場合のみ `/2` に上げます。

---

## 3. JSON の形式と Schema

### 3.1 `manifest.json`（[manifest.schema.json](../schemas/manifest.schema.json)）

- `schema`: `"folkmusicsplit.manifest/1"`
- `tool`: `{"name": "folkmusicsplit", "version": "..."}`
- `created_at`: UTC ISO 8601 時刻
- `input`: `{"name": ファイル名, "duration_s": 秒, "sample_rate": Hz, "frames": フレーム数}`
- `ensemble`: `{"requested": 指定パート配列または null, "detection": 自動判定の有効/無効}`
- `parts`: `uta` / `taiko` / `fue` / `kane` ごとに `label`, `requested`, `kept`, `share_pct`（残したパートは `file`, `peak`, `peak_dbfs`, `rms_dbfs` を含む）
- `detection`: `rules`, `share_pct`, `absent`（省かれたパート）, `merged_into`（太鼓・鉦の片方を他方へ戻した記録）
- `global_gain_db`: 全パート共通ゲイン（クリップ回避時以外は `0.0`）
- `models`: 使用したモデルの `name`, `role`, `sha256`, `license`, `source`
- `percussion_split`: `"drumsep"` / `"spectral"` / `null`
- `steps`: 各分離ステップの `signature`, `time_s`, `vram_peak_mib`

### 3.2 `events.json`（[events.schema.json](../schemas/events.schema.json)）

- `schema`: `"folkmusicsplit.events/1"`
- `beats`: 追跡された拍の時刻配列（秒）
- `tempo_bpm`: 拍間隔の中央値から求めた平均テンポ
- `parts.taiko.source`: `stem`（`stems/taiko.flac`）と `video`（映像未使用時は `null`、使用時は `name`, `fps`, `face`, `visible_face`, `stick_side`, `lag_frames`）
- `parts.taiko.rim`: `gap_db`, `threshold_db`（縁打ち分離を行えない場合は `null`）
- `parts.taiko.counts`: `right`, `left`, `rim`, `recovered` の件数
- `parts.taiko.events`: 打点ごとの配列
  - `time`: 打点時刻（秒）
  - `grid`: 16 分音符グリッド位置（`beats[0]` が `0`）
  - `beat`: 小数で表した拍位置
  - `kind`: `"right"` | `"left"` | `"rim"`
  - `velocity`: 0.0〜1.0
  - `level_db`: 音量 dBFS（`"recovered": true` の打点は `null`）
  - `confidence`: 判定信頼度 0.0〜1.0
  - `source`: `"audio"` | `"video"` | `"video+audio"`
  - `recovered`: 取りこぼし補正の打点かどうか（`true`/`false`）

### 3.3 `score/compare.json`（[compare.schema.json](../schemas/compare.schema.json)）

- `schema`: `"folkmusicsplit.compare/1"`
- `reference`: `{"name": ファイル名, "measures": 小節数, "unfold_mode": "auto" | "explicit", "unfolded_measures": 展開後の小節番号配列}`
- `warnings`: 参照楽譜の読み込み時の警告一覧（例: 16 分に乗らない音価の丸め）
- `summary`: `total_cost`, `matched_segments`, `free_segments`, `with_recovered`, `without_recovered`
  - 各指標は `ref_notes`, `perf_notes`, `pos_match`, `exact_match`, `side_mismatch`, `extra`, `missed`, `recall`（再現率）, `precision`（適合率）, `side_accuracy`（左右の一致）, `exact_rate`（楽譜どおり）
- `sections`: 練習記号（`A`, `B`, ...）ごとの `with_recovered` / `without_recovered`
- `segments`: 演奏順の対応付け区間一覧（`kind`: `"ref"` | `"free"`, `measure`, `measure_index`, `unfolded_pos`, `start_beat`, `time_s`, `perf_beats`, `ref_beats`）

---

## 4. 進捗イベント（`progress` / `--progress-json`）

CLI に `--progress-json` を付けると標準出力に 1 行 1 JSON（JSON Lines）で出力され、Python API では同じ `dict` が `progress(ev)` コールバックに渡ります。

```json
{"step": "voice", "status": "start", "model": "BS-Roformer-Resurrection.ckpt", "fraction": 0.08}
```

- `step`: 実行中の段階名（`convert`, `voice`, `wind`, `percussion`, `percussion_split`, `detect`, `export`, `taiko.onsets`, ..., `score.midi`, ..., `reference.align`, ..., `score`）
- `status`: `"start"` | `"done"` | `"skip"`
- `fraction`: `0.0`〜`1.0` の単調非減少の進捗目安。`run_all`（および `all` コマンド）では概ね分離 `0.0〜0.80`、太鼓解析 `0.80〜0.95`、楽譜化 `0.95〜1.00` に割り当てます。

---

## 5. CLI 終了コード

| コード | 意味 | 主な原因 |
|---|---|---|
| `0` | 成功 | 正常終了（`all` で太鼓が鳴っていないため後段を省いた場合も含む） |
| `1` | 失敗 | `check` の検証 NG、`models verify` の照合 NG、予期しない失敗 |
| `2` | 入力不正 | `api.InputError`（入力ファイル欠損、非対応形式、`--face` / `--order` / `--time` 不正、打点 0 件、3 音高以上の参照楽譜など） |
| `3` | GPU メモリ不足 | `api.GpuMemoryError`（CUDA OOM） |
