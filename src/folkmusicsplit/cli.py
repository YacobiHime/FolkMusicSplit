"""コマンドライン。

  folkmusicsplit models list|verify|fetch   モデルの一覧・照合・取得
  folkmusicsplit separate INPUT --out DIR   4パートの分離。鳴っていないパートは省く
  folkmusicsplit check DIR                  分離の出力の検証
  folkmusicsplit taiko DIR                  太鼓の解析（M2）
  folkmusicsplit score DIR                  楽譜化・比較（M3・M4）
  folkmusicsplit all INPUT --out DIR        上をまとめて実行

終了コード: 0 成功 / 1 失敗 / 2 入力不正 / 3 GPU メモリ不足
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .models import ModelError, copy_from, download, verify
from .settings import catalog, default_config, model_dir, part_ids

EXIT_OK, EXIT_FAIL, EXIT_BAD_INPUT, EXIT_OOM = 0, 1, 2, 3

NOT_YET = {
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


def _cmd_separate(args) -> int:
    from .pipeline import InputError, run
    from .separators import is_cuda_oom

    cfg = {}
    if args.device:
        cfg["device"] = args.device
    if args.no_detect:
        cfg["detection"] = {**default_config()["detection"], "enabled": False}
    ensemble = None
    if args.ensemble is not None:
        ensemble = [p.strip() for p in args.ensemble.split(",") if p.strip()]

    def progress(ev):
        if args.progress_json:
            print(json.dumps(ev, ensure_ascii=False), flush=True)
        else:
            extra = "".join(f" {k}={v}" for k, v in ev.items() if k not in ("step", "status"))
            print(f"[{ev['step']}] {ev['status']}{extra}", file=sys.stderr, flush=True)

    try:
        man = run(args.input, args.out, config=cfg, ensemble=ensemble, force=args.force, progress=progress)
    except InputError as e:
        print(f"入力エラー: {e}", file=sys.stderr)
        return EXIT_BAD_INPUT
    except Exception as e:
        if is_cuda_oom(e):
            print(f"GPU メモリ不足: {e}", file=sys.stderr)
            return EXIT_OOM
        raise
    kept = [p for p, i in man["parts"].items() if i["kept"]]
    print(f"出力: {args.out}  パート: {', '.join(kept) or 'なし'}  省いた: {', '.join(man['detection']['absent']) or 'なし'}", file=sys.stderr)
    return EXIT_OK


def _cmd_check(args) -> int:
    from .check import check

    problems, info = check(args.dir)
    for p in problems:
        print(f"NG: {p}")
    print(json.dumps(info, ensure_ascii=False))
    return EXIT_OK if not problems else EXIT_FAIL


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

    s = sub.add_parser("separate", help="4パート（唄・太鼓・笛・手平鉦）に分離する。鳴っていないパートは省く")
    s.add_argument("input", help="音声・動画ファイル（ffmpeg で読めるもの）")
    s.add_argument("--out", required=True, help="出力先のフォルダ")
    s.add_argument("--ensemble", help="編成を指定（例: uta,taiko,kane）。指定すると自動の判定はしない")
    s.add_argument("--no-detect", action="store_true", help="鳴っていないパートを省く判定をしない")
    s.add_argument("--device", choices=["cuda", "cpu"])
    s.add_argument("--force", action="store_true", help="前回の途中結果を使わず、全部やり直す")
    s.add_argument("--progress-json", action="store_true", help="進捗を JSON Lines で標準出力に出す")
    s.set_defaults(func=_cmd_separate)

    c = sub.add_parser("check", help="分離の出力を検証する")
    c.add_argument("dir")
    c.set_defaults(func=_cmd_check)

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
