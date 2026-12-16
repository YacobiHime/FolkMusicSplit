# コピー元との対応

他のリポジトリから写したコードと記録の対応。コピー元は変更しない。

| 本リポジトリ | コピー元 | 内容 |
|---|---|---|
| `MODELS.md`、`SHA256SUMS.txt`、`catalog.yaml` の `models` | `YacobiHime/stem-splitter`（`~/music_split_server`）の `models/MODELS.md` と重み・設定ファイルの sha256（2026-12-16 時点） | 使う3モデルの配布元・ライセンス表記・sha256 |

| `src/folkmusicsplit/audio.py` | stem-splitter の `pipeline/audio.py` | `convert_to_wav`・`read`・`write`・`write_flac`・`fit_length`・`loudest_window_dbfs`・`window_rms`・`active_share`・`stats` をそのまま写した（m4a と decode は除いた） |
| `src/folkmusicsplit/pipeline.py` | stem-splitter の `pipeline/run.py` | カスケード・残差・ステップの署名による再開・全パート共通ゲインの考え方を、4パート用に書き直した（コードは新規）。鳴っていないパートの判定の指標は `run.py` の `detect_parts`（15 dB・5%）と同じ |
| `MODELS.md` の DrumSep の行 | stem-splitter の `models/MODELS.md` | sha256 と配布元の記録 |

| `src/folkmusicsplit/taiko/` | 萩荘鶏舞の採譜実験のスクリプト（2026-12-15〜16、作者本人の手元の資料。非公開） | 打点の検出・共鳴の測り方・拍とグリッド・映像の接触の指標・取りこぼしの補正・面ごとの音の切り分けの方法とパラメータ。録画の条件に依存する部分は一般化して書き直した（docs/design.md §5.7） |
| `src/folkmusicsplit/notation/` | 萩荘鶏舞の採譜実験のスクリプト（非公開の手元資料）から方法を写した | 拍ごとの16分グリッド→音符・休符・連桁の組み立て、MusicXML 生成、verovio＋cairosvg＋pymupdf による PDF 化、2トラック MIDI 書き出しの方法 |
| `src/folkmusicsplit/reference/` | 萩荘鶏舞の採譜実験のスクリプト（非公開の手元資料）から方法を写した | 参照楽譜の展開・動的計画法による拍列の対応付け・一致率計算・2段比較および楽譜形式の MusicXML/PDF 生成の方法（参照楽譜のデータ自体は含まない） |
