# モデル

重みは Git に入れない。`scripts/fetch-models.sh` で `models/` に取得し、[SHA256SUMS.txt](SHA256SUMS.txt) と照合する。
同じ内容を `src/folkmusicsplit/catalog.yaml` の `models` にも持っている（試験で一致を確かめている）。
ライセンス表記が無い・未確認のモデルも使ってよいが、使うものは必ずここに記録する。

| 役割 | 名前（pymss） | models/ 内のパス | 配布元 | ライセンス表記 | sha256（重み） |
|---|---|---|---|---|---|
| 声（唄・掛け声） | `BS-Roformer-Resurrection.ckpt` | `vocal/vocal_extraction/` | https://huggingface.co/pcunwa/BS-Roformer-Resurrection | 表記なし | `9dbfe5cb572e4ed32a15ec727d7bd06c8d7aba97509e6fda5bc008bb1e0b2dd5` |
| 笛（木管） | `bs_mega_53stem_woodwind_mvsep.ckpt` | `music_stems/mega_53_stems/` | pymss カタログ（HuggingFace ミラー）。オリジナル配布元は未確認 | 未確認 | `9a1335d2cd21cd4fdd6964e7ab96c9e9776b2643644f763e2f59bb6c53d39060` |
| 打物 → 太鼓 / 手平鉦 | `MDX23C-DrumSep-aufr33-jarredou.ckpt` | `music_stems/drum_stems/` | pymss カタログ（HuggingFace ミラー）。オリジナル配布元は未確認 | 未確認 | `d2a4aa53eb584d21eead358a4e66d1882ad182911be018f052b5da73be9096d0` |
| 打物（太鼓・手平鉦） | `BS-Roformer-SW.ckpt` | `music_stems/six_stem/` | https://huggingface.co/enerjazzer/BS-ROFO-SW-Fixed （元の配布アカウントは削除済み。作者は未確認） | unknown | `24e7d35ee9c64415673d3fd33e06a67cac2c103c5df6267ba1576459c775916e` |

付随する設定ファイル（`.yaml`）の sha256 は [SHA256SUMS.txt](SHA256SUMS.txt) にある。

記録の出典: `YacobiHime/stem-splitter` の `models/MODELS.md`（2026-12-16 時点）。
