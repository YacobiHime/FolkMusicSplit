"""コマンドライン。

  folkmusicsplit models list|verify|fetch   モデルの一覧・照合・取得
  folkmusicsplit separate INPUT --out DIR   4パートの分離。鳴っていないパートは省く
  folkmusicsplit check DIR                  分離の出力の検証
  folkmusicsplit frame VIDEO --out PNG      面の円を指定するための1コマ書き出し
  folkmusicsplit taiko DIR [--video V --face x,y,r]  太鼓の打点を右・左・縁に分けて書き起こす
  folkmusicsplit score DIR                  楽譜化・比較（M3・M4）
  folkmusicsplit all INPUT --out DIR        上をまとめて実行

終了コード: 0 成功 / 1 失敗 / 2 入力不正 / 3 GPU メモリ不足
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, api
from .models import ModelError, copy_from, download, verify
from .settings import catalog, model_dir, part_ids

EXIT_OK, EXIT_FAIL, EXIT_BAD_INPUT, EXIT_OOM = 0, 1, 2, 3


def _make_progress(progress_json: bool):
    def progress(ev):
        if progress_json:
            print(json.dumps(ev, ensure_ascii=False), flush=True)
        else:
            extra = "".join(f" {k}={v}" for k, v in ev.items() if k not in ("step", "status", "fraction"))
            print(f"[{ev['step']}] {ev['status']}{extra}", file=sys.stderr, flush=True)

    return progress


def _separate_options(args) -> tuple[bool, list[str] | None]:
    detect = not args.no_detect
    ensemble = None
    if args.ensemble is not None:
        ensemble = [p.strip() for p in args.ensemble.split(",") if p.strip()]
    return detect, ensemble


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
    detect, ensemble = _separate_options(args)
    progress = _make_progress(args.progress_json)

    try:
        man = api.separate(
            args.input,
            args.out,
            ensemble=ensemble,
            detect=detect,
            device=args.device,
            force=args.force,
            progress=progress,
        )
    except api.InputError as e:
        print(f"入力エラー: {e}", file=sys.stderr)
        return EXIT_BAD_INPUT
    except api.GpuMemoryError as e:
        print(f"{e}", file=sys.stderr)
        return EXIT_OOM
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


def _cmd_frame(args) -> int:
    try:
        res = api.extract_frame(args.video, args.out, time=args.time)
    except api.InputError as e:
        print(f"入力エラー: {e}", file=sys.stderr)
        return EXIT_BAD_INPUT
    print(json.dumps(res, ensure_ascii=False))
    return EXIT_OK


def _cmd_taiko(args) -> int:
    progress = _make_progress(args.progress_json)
    try:
        doc = api.analyze_taiko(
            args.dir,
            video=args.video,
            face=args.face,
            visible_face=args.visible_face,
            stick_side=args.stick_side,
            progress=progress,
        )
    except api.InputError as e:
        print(f"入力エラー: {e}", file=sys.stderr)
        return EXIT_BAD_INPUT
    c = doc["parts"]["taiko"]["counts"]
    print(f"右の面 {c['right']}・左の面 {c['left']}・縁打ち {c['rim']}・補正 {c['recovered']}（{args.dir}/events.json）", file=sys.stderr)
    return EXIT_OK


def _cmd_score(args) -> int:
    progress = _make_progress(args.progress_json)
    try:
        res = api.make_score(
            args.dir,
            title=args.title,
            reference=args.reference,
            order=args.order,
            progress=progress,
        )
    except api.InputError as e:
        print(f"入力エラー: {e}", file=sys.stderr)
        return EXIT_BAD_INPUT
    msg = f"楽譜: {res['measures']}小節 / {res['pages']}ページ（{res['pdf']}）"
    if "reference" in res:
        wr = res["reference"]["summary"]["with_recovered"]
        msg += f" / 参照比較: 楽譜どおり {wr['exact_rate'] * 100:.1f}%・左右一致 {wr['side_accuracy'] * 100:.1f}%"
    print(msg, file=sys.stderr)
    return EXIT_OK


def _cmd_all(args) -> int:
    detect, ensemble = _separate_options(args)
    progress = _make_progress(args.progress_json)

    try:
        out = api.run_all(
            args.input,
            args.out,
            ensemble=ensemble,
            detect=detect,
            device=args.device,
            force=args.force,
            video=args.video,
            face=args.face,
            visible_face=args.visible_face,
            stick_side=args.stick_side,
            reference=args.reference,
            title=args.title,
            order=args.order,
            progress=progress,
        )
    except api.InputError as e:
        print(f"入力エラー: {e}", file=sys.stderr)
        return EXIT_BAD_INPUT
    except api.GpuMemoryError as e:
        print(f"{e}", file=sys.stderr)
        return EXIT_OOM

    man = out["manifest"]
    kept = [p for p, i in man["parts"].items() if i["kept"]]
    if out["skipped_taiko"]:
        print(
            f"完了: パート {', '.join(kept) or 'なし'}（太鼓が鳴っていないため解析・楽譜化は省略しました）",
            file=sys.stderr,
        )
        return EXIT_OK

    c = out["events"]["parts"]["taiko"]["counts"]
    res = out["score"]
    print(
        f"完了: パート {', '.join(kept) or 'なし'} / "
        f"右 {c['right']}・左 {c['left']}・縁 {c['rim']}・補正 {c['recovered']} / "
        f"{res['measures']}小節・{res['pages']}ページ（{res['pdf']}）",
        file=sys.stderr,
    )
    return EXIT_OK


def _add_separate_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("input", help="音声・動画ファイル（ffmpeg で読めるもの）")
    p.add_argument("--out", required=True, help="出力先のフォルダ")
    p.add_argument("--ensemble", help="編成を指定（例: uta,taiko,kane）。指定すると自動の判定はしない")
    p.add_argument("--no-detect", action="store_true", help="鳴っていないパートを省く判定をしない")
    p.add_argument("--device", choices=["cuda", "cpu"])
    p.add_argument("--force", action="store_true", help="前回の途中結果を使わず、全部やり直す")


def _add_taiko_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--video", help="同じ演奏の動画（左右の判定と取りこぼしの補正に使う）")
    p.add_argument("--face", help="動画で見えている面の円 'x,y,r'（元の動画の画素）")
    p.add_argument("--visible-face", choices=["right", "left"], default="right", help="見えている面が右か左か（既定 right）")
    p.add_argument("--stick-side", choices=["left", "right"], default="left", help="バチが面に入ってくる側（画面上、既定 left）")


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
    _add_separate_args(s)
    s.add_argument("--progress-json", action="store_true", help="進捗を JSON Lines で標準出力に出す")
    s.set_defaults(func=_cmd_separate)

    c = sub.add_parser("check", help="分離の出力を検証する")
    c.add_argument("dir")
    c.set_defaults(func=_cmd_check)

    fr = sub.add_parser("frame", help="動画から面の円を指定するための 1 コマを PNG で書き出す")
    fr.add_argument("video", help="動画ファイル")
    fr.add_argument("--out", required=True, help="書き出す PNG ファイル")
    fr.add_argument("--time", type=float, help="切り出す時刻（秒。省略時は動画の長さの 1/3）")
    fr.set_defaults(func=_cmd_frame)

    t = sub.add_parser("taiko", help="太鼓の打点を右の面・左の面・縁打ちに分けて書き起こす（separate の後）")
    t.add_argument("dir", help="separate の出力フォルダ")
    _add_taiko_args(t)
    t.add_argument("--progress-json", action="store_true")
    t.set_defaults(func=_cmd_taiko)

    sc = sub.add_parser("score", help="events.json から太鼓の MIDI・MusicXML・PDF を作る（taiko の後）")
    sc.add_argument("dir", help="taiko の出力フォルダ（events.json を含む）")
    sc.add_argument("--title", help="楽譜の題名（省略時は入力ファイル名から作る）")
    sc.add_argument("--reference", help="参照楽譜の MusicXML（対応付け・比較・楽譜形式の PDF を作る）")
    sc.add_argument("--order", help="参照楽譜の演奏順を明示（例: \"1-8,1-6,9-12\"）")
    sc.add_argument("--progress-json", action="store_true")
    sc.set_defaults(func=_cmd_score)

    al = sub.add_parser("all", help="separate → taiko → score をまとめて実行する")
    _add_separate_args(al)
    _add_taiko_args(al)
    al.add_argument("--title", help="楽譜の題名（省略時は入力ファイル名から作る）")
    al.add_argument("--reference", help="参照楽譜の MusicXML（対応付け・比較・楽譜形式の PDF を作る）")
    al.add_argument("--order", help="参照楽譜の演奏順を明示（例: \"1-8,1-6,9-12\"）")
    al.add_argument("--progress-json", action="store_true")
    al.set_defaults(func=_cmd_all)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
