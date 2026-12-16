# コピー元との対応

他のリポジトリから写したコードと記録の対応。コピー元は変更しない。

| 本リポジトリ | コピー元 | 内容 |
|---|---|---|
| `MODELS.md`、`SHA256SUMS.txt`、`catalog.yaml` の `models` | `YacobiHime/stem-splitter`（`~/music_split_server`）の `models/MODELS.md` と重み・設定ファイルの sha256（2026-12-16 時点） | 使う3モデルの配布元・ライセンス表記・sha256 |

| `src/folkmusicsplit/audio.py` | stem-splitter の `pipeline/audio.py` | `convert_to_wav`・`read`・`write`・`write_flac`・`fit_length`・`loudest_window_dbfs`・`window_rms`・`active_share`・`stats` をそのまま写した（m4a と decode は除いた） |
| `src/folkmusicsplit/pipeline.py` | stem-splitter の `pipeline/run.py` | カスケード・残差・ステップの署名による再開・全パート共通ゲインの考え方を、4パート用に書き直した（コードは新規）。鳴っていないパートの判定の指標は `run.py` の `detect_parts`（15 dB・5%）と同じ |
| `MODELS.md` の DrumSep の行 | stem-splitter の `models/MODELS.md` | sha256 と配布元の記録 |

M2 以降で萩荘鶏舞の採譜実験のスクリプト（非公開の手元資料）を写すときに、ここへ追記する。
