"""コマンドライン。

  folkmusicsplit models list|verify|fetch   モデルの一覧・照合・取得（M0）
  folkmusicsplit separate INPUT --out DIR   4パートの分離（M1）
  folkmusicsplit taiko DIR                  太鼓の解析（M2）
  folkmusicsplit score DIR                  楽譜化・比較（M3・M4）
  folkmusicsplit check DIR                  出力の検証（M1）
  folkmusicsplit all INPUT --out DIR        上をまとめて実行

終了コード: 0 成功 / 1 失敗 / 2 入力不正 / 3 GPU メモリ不足
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .models import ModelError, copy_from, download, verify
from .settings import catalog, model_dir, part_ids

EXIT_OK, EXIT_FAIL, EXIT_BAD_INPUT, EXIT_OOM = 0, 1, 2, 3

NOT_YET = {
    "separate": "M1",
    "check": "M1",
    "taiko": "M2",
    "score": "M3",
    "all": "M3",
}


def _cmd_models(args) -> int:
    mdir = Path(args.model_dir).resolve() if args.model_dir else model_dir()
    reg = catalog()["models"]
    if args.action == "list":
        for name, m in reg.items():
            print(f"{name}\t{m['role']}\t{m['license']}\t{m['source']}")
        print(f"\n置き場所: {mdir}")
        return EXIT_OK
    if args.action == "verify":
        status = verify(mdir)
        for f, s in status:
            print(f"{s:8s} {f.relpath}")
        return EXIT_OK if all(s == "ok" for _, s in status) else EXIT_FAIL
    if args.action == "fetch":
        try:
            lines = copy_from(Path(args.source), mdir) if args.source else download(mdir)
        except ModelError as e:
            print(f"エラー: {e}", file=sys.stderr)
            return EXIT_FAIL
        print("\n".join(lines))
        return EXIT_OK
    return EXIT_BAD_INPUT


def _not_yet(args) -> int:
    print(f"`{args.command}` はまだ実装していません（{NOT_YET[args.command]} で実装予定。docs/design.md §9）", file=sys.stderr)
    return EXIT_FAIL


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="folkmusicsplit", description="郷土芸能（" + "・".join(catalog()["parts"][k]["label"] for k in part_ids()) + "）の音源分離と太鼓の採譜")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    m = sub.add_parser("models", help="モデルの一覧・照合・取得")
    m.add_argument("action", choices=["list", "verify", "fetch"])
    m.add_argument("--model-dir", help="モデルの置き場所（既定: $FOLKMUSICSPLIT_MODEL_DIR か ./models）")
    m.add_argument("--from", dest="source", help="fetch: この置き場所から読み取り専用でコピーする（例: ~/music_split_server/models）")
    m.set_defaults(func=_cmd_models)

    for name in NOT_YET:
        s = sub.add_parser(name, help=f"（{NOT_YET[name]} で実装予定）")
        s.add_argument("args", nargs=argparse.REMAINDER)
        s.set_defaults(func=_not_yet)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
