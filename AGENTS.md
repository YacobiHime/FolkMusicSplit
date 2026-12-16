# AGENTS.md

郷土芸能（唄・太鼓・笛・手平鉦）の音源分離・太鼓の採譜・楽譜化の部品。設計と段階は [docs/design.md](docs/design.md)。

## 絶対に守ること

- **公開リポジトリ。** 音源・動画・分離結果・モデル重み・MIDI/楽譜の出力をコミットしない。`.gitignore` 済み（`models/`・`data/`・`out/`、音声・動画・MIDI の拡張子）。
- **楽譜の原本と、それを書き写したデータ（音符・歌詞）、保存会から受け取った資料、個人情報をコミットしない。** 評価用の参照楽譜は手元の `data/`（Git 対象外）に置く。
- 試験は合成の信号・合成の映像だけで作る。実際の録音での評価は手元で行い、数値だけを文書に書く。
- `~/music_split_server`（YacobiHime/stem-splitter）は**変更しない。** 読む・コピーする（重みは sha256 を照合）だけ。コードを写したら [UPSTREAM.md](UPSTREAM.md) に対応を書く。
- FPA（rsimd/FPA-DigitalArchive、非公開）のコードは写さない。
- 新しいモデルは、配布元・ライセンス表記・sha256 を `src/folkmusicsplit/catalog.yaml`、[MODELS.md](MODELS.md)、[SHA256SUMS.txt](SHA256SUMS.txt) の3か所に書く（試験で照合している）。
- GPU は RTX 4060 Ti 16GB の1枚を他のサービスと共有している。重いモデルは同時に載せない。長い処理は、まず短いクリップか1件で確かめてから全体に進む。

## 環境

- `uv sync`（基本）、`uv sync --extra separation --extra analysis --extra notation`（全部）。Python 3.12、torch 2.11.0+cu128。
- 依存を足したら `pyproject.toml` でバージョンを固定し、`uv lock` する。
- ffmpeg が必要。

## 構成

| パス | 役割 |
|---|---|
| `src/folkmusicsplit/catalog.yaml` | パート・太鼓の打ち方と譜表の位置・分離の手順・モデルの記録（名前・パス・sha256・配布元・ライセンス） |
| `src/folkmusicsplit/config.yaml` | 実行設定（デバイス、モデルの置き場所、無い楽器を省く判定の閾値） |
| `src/folkmusicsplit/models.py` | 重みの取得（コピー／ダウンロード）と照合 |
| `src/folkmusicsplit/pipeline.py` | 4パートの分離（カスケード・鳴っていないパートの判定・書き出し・manifest・再開） |
| `src/folkmusicsplit/separators.py` | pymss でモデルを動かす部分。試験では偽の分離器に差し替える |
| `src/folkmusicsplit/percussion_split.py` | 打物 → 太鼓 / 手平鉦の spectral 方式 |
| `src/folkmusicsplit/check.py` | 分離の出力の検証 |
| `src/folkmusicsplit/audio.py` | 音声の入出力（stem-splitter から写した） |
| `src/folkmusicsplit/taiko/` | 太鼓の解析: `onsets`（打点・共鳴）、`grid`（拍・16分）、`strokes`（縁打ち・左右）、`video`（見えている面への接触）、`__init__`（run・補正・events.json・面ごとの音） |
| `src/folkmusicsplit/notation/` | 楽譜化: `events`（拍グリッド・小節）、`midi`（2トラック MIDI）、`musicxml`（打楽器用五線譜）、`render`（verovio → A4 PDF）、`__init__`（`score`） |
| `src/folkmusicsplit/reference/` | 参照楽譜: `musicxml_in`（MusicXML 読み込み）、`unfold`（展開）、`align`（DP 対応付け）、`compare`（一致率・比較・楽譜形式）、`__init__`（`run`） |
| `src/folkmusicsplit/errors.py` | 公開例外の基底（`InputError`, `GpuMemoryError`） |
| `src/folkmusicsplit/api.py` | 組み込み向けの安定した Python API（`separate`, `analyze_taiko`, `make_score`, `run_all`, `extract_frame`, `validate`） |
| `src/folkmusicsplit/cli.py` | CLI（`folkmusicsplit`） |
| `schemas/` | 出力 JSON 契約の JSON Schema（`manifest` / `events` / `compare`） |
| `docs/` | 設計（`design.md`）、出力契約（`contracts.md`）、組み込み手順（`integration.md`） |
| `scripts/fetch-models.sh` | 重みの取得 |
| `tests/` | CPU だけで動く試験 |

## 確認

```bash
uv run pytest
uv run folkmusicsplit models verify
uv run folkmusicsplit separate data/<30秒のクリップ> --out out/<名前> && uv run folkmusicsplit check out/<名前>
```

分離の変更後は、まず30秒のクリップで separate → check を通し、問題なければ全編で確かめる。
