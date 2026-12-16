#!/usr/bin/env bash
# モデル重みを models/ に取得して sha256 を照合する。
#   scripts/fetch-models.sh                          配布元（pymss カタログ）から取得（分離の extra が必要）
#   scripts/fetch-models.sh ~/music_split_server/models   既存の置き場所から読み取り専用でコピー
# 置き場所は環境変数 FOLKMUSICSPLIT_MODEL_DIR で変えられる（既定 ./models）。
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ $# -ge 1 ]]; then
  uv run folkmusicsplit models fetch --from "$1"
else
  uv run --extra separation folkmusicsplit models fetch
fi
uv run folkmusicsplit models verify
