"""M6: 安定した Python API・JSON Schema 検証・frame・--order・（演奏なし）表記。CPU・合成データのみ。"""
from __future__ import annotations

import builtins
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from folkmusicsplit import api, cli, pipeline, separators
from folkmusicsplit.notation import NotationInputError
from folkmusicsplit.reference import ReferenceInputError
from folkmusicsplit.taiko import TaikoInputError

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_m1  # noqa: E402
import test_m2  # noqa: E402
import test_m4  # noqa: E402


def test_exception_hierarchy_and_oom_exit_code(tmp_path, monkeypatch):
    assert issubclass(pipeline.InputError, api.InputError)
    assert issubclass(TaikoInputError, api.InputError)
    assert issubclass(NotationInputError, api.InputError)
    assert issubclass(ReferenceInputError, api.InputError)

    src = test_m1._write(tmp_path, test_m1._signal())

    class OomSep:
        def separate(self, mix, stems):
            raise RuntimeError("CUDA out of memory. Tried to allocate 2.00 GiB")

        def close(self):
            pass

    monkeypatch.setattr(separators, "PymssLoader", lambda model_dir, device="cuda": (lambda name: OomSep()))
    with pytest.raises(api.GpuMemoryError):
        api.separate(src, tmp_path / "oom1", device="cpu")
    assert cli.main(["separate", str(src), "--out", str(tmp_path / "oom2"), "--device", "cpu"]) == cli.EXIT_OOM
    assert cli.main(["all", str(src), "--out", str(tmp_path / "oom3"), "--device", "cpu"]) == cli.EXIT_OOM


def test_api_progress_monotonic_and_run_all(tmp_path, monkeypatch):
    src = test_m1._write(tmp_path, test_m1._signal())
    calls: list[str] = []
    monkeypatch.setattr(
        separators,
        "PymssLoader",
        lambda model_dir, device="cuda": (lambda name: test_m1.FakeSep(name, calls)),
    )

    evs_all: list[dict] = []
    out_dir = tmp_path / "api_all"
    res = api.run_all(src, out_dir, device="cpu", progress=evs_all.append)
    assert not res["skipped_taiko"]
    assert res["manifest"]["schema"] == "folkmusicsplit.manifest/1"
    assert res["events"]["schema"] == "folkmusicsplit.events/1"
    assert Path(res["score"]["pdf"]).exists()

    fracs = [e["fraction"] for e in evs_all]
    assert fracs and all(0.0 <= f <= 1.0 for f in fracs)
    assert fracs == sorted(fracs)
    assert fracs[-1] == 1.0

    # 太鼓が省かれた場合も fraction=1.0 で正常終了する
    evs_skip: list[dict] = []
    res_skip = api.run_all(src, tmp_path / "api_skip", ensemble=["uta", "fue"], device="cpu", progress=evs_skip.append)
    assert res_skip["skipped_taiko"]
    assert res_skip["events"] is None and res_skip["score"] is None
    assert evs_skip[-1]["fraction"] == 1.0

    # 個別 API 呼び出しでも動く
    out_sep = tmp_path / "api_step"
    evs_step: list[dict] = []
    api.separate(src, out_sep, device="cpu", progress=evs_step.append)
    api.analyze_taiko(out_sep, progress=evs_step.append)
    api.make_score(out_sep, progress=evs_step.append)
    assert (out_sep / "score" / "taiko.pdf").exists()


def test_schemas_and_validate(tmp_path, monkeypatch):
    src = test_m1._write(tmp_path, test_m1._signal())
    ref_path = test_m4._make_synth_ref(tmp_path)
    calls: list[str] = []
    monkeypatch.setattr(
        separators,
        "PymssLoader",
        lambda model_dir, device="cuda": (lambda name: test_m1.FakeSep(name, calls)),
    )
    out_dir = tmp_path / "validated"
    api.run_all(src, out_dir, device="cpu", reference=ref_path)

    assert api.validate(out_dir) == []
    assert api.validate(tmp_path / "empty_dir") != []

    # events.json の kind を壊す → validate が検出
    ev_path = out_dir / "events.json"
    orig_ev = ev_path.read_text(encoding="utf-8")
    bad_ev = json.loads(orig_ev)
    bad_ev["parts"]["taiko"]["events"][0]["kind"] = "invalid_kind"
    ev_path.write_text(json.dumps(bad_ev), encoding="utf-8")
    assert any("events.json" in p for p in api.validate(out_dir))

    # jsonschema が無い場合のフォールバックでも検出する
    real_import = builtins.__import__

    def no_jsonschema(name, *args, **kwargs):
        if name == "jsonschema":
            raise ImportError("no jsonschema")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_jsonschema)
    assert any("events.json" in p for p in api.validate(out_dir))
    ev_path.write_text(orig_ev, encoding="utf-8")
    assert api.validate(out_dir) == []


def test_frame_cli_and_api(tmp_path, capsys):
    events = test_m2._pattern(n_beats=6)
    dur = 2.0
    vid = tmp_path / "synth.mkv"
    test_m2._video(events, dur, vid)

    png1 = tmp_path / "frames" / "auto.png"
    info = api.extract_frame(vid, png1)
    assert png1.exists() and png1.stat().st_size > 0
    assert info["width"] == test_m2.W and info["height"] == test_m2.H
    assert 0.0 <= info["time_s"] <= dur

    png2 = tmp_path / "frames" / "cli.png"
    capsys.readouterr()
    assert cli.main(["frame", str(vid), "--out", str(png2), "--time", "0.5"]) == cli.EXIT_OK
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["width"] == test_m2.W and parsed["height"] == test_m2.H
    assert parsed["time_s"] == 0.5 and png2.exists()

    assert cli.main(["frame", str(tmp_path / "missing.mkv"), "--out", str(png2)]) == cli.EXIT_BAD_INPUT
    assert cli.main(["frame", str(vid), "--out", str(png2), "--time", "-1"]) == cli.EXIT_BAD_INPUT
    assert cli.main(["frame", str(vid), "--out", str(png2), "--time", "99"]) == cli.EXIT_BAD_INPUT


def test_explicit_order_and_unplayed_label(tmp_path):
    ref_path = test_m4._make_synth_ref(tmp_path)  # 6小節: 1..6
    out_dir = tmp_path / "order_out"
    out_dir.mkdir()

    # 小節 1, 2, 1 を演奏（3〜6 は未演奏 → 先頭の 3 にだけ「（演奏なし）」が付く）
    perf_grids = [
        "C---", "C-A-", "C---", "----",
        "A-A-", "C---", "C-C-", "A---",
        "C---", "C-A-", "C---", "----",
    ]
    beats = [1.0 + i * 0.5 for i in range(len(perf_grids) + 4)]
    raw_events = []
    for bi, gstr in enumerate(perf_grids):
        for j, ch in enumerate(gstr):
            if ch == "-":
                continue
            raw_events.append(
                {
                    "time": beats[bi] + j * 0.125,
                    "grid": bi * 4 + j,
                    "beat": bi + j * 0.25,
                    "kind": "right" if ch == "C" else "left",
                    "velocity": 0.8,
                    "level_db": -12.0,
                    "confidence": 0.9,
                    "source": "audio",
                    "recovered": False,
                }
            )
    ev_doc = {
        "schema": "folkmusicsplit.events/1",
        "tool": {"name": "folkmusicsplit", "version": "0.0.1"},
        "created_at": "2026-12-16T00:00:00+00:00",
        "beats": beats,
        "tempo_bpm": 120.0,
        "parts": {
            "taiko": {
                "source": {"stem": "stems/taiko.flac", "video": None},
                "rim": {"gap_db": None, "threshold_db": None},
                "counts": {"right": 0, "left": 0, "rim": 0, "recovered": 0},
                "events": raw_events,
            }
        },
    }
    (out_dir / "events.json").write_text(json.dumps(ev_doc), encoding="utf-8")

    rc = cli.main(["score", str(out_dir), "--reference", str(ref_path), "--order", "1-2,1"])
    assert rc == cli.EXIT_OK
    assert api.validate(out_dir) == []

    cmp_doc = json.loads((out_dir / "score" / "compare.json").read_text(encoding="utf-8"))
    assert cmp_doc["reference"]["unfold_mode"] == "explicit"
    assert cmp_doc["reference"]["unfolded_measures"] == ["1", "2", "1"]

    sf_root = ET.fromstring((out_dir / "score" / "taiko_score_format.musicxml").read_text(encoding="utf-8"))
    unplayed_words = [w.text for w in sf_root.findall(".//words") if w.text == "（演奏なし）"]
    assert len(unplayed_words) == 1
    m3 = next(m for m in sf_root.findall(".//part/measure") if m.attrib.get("number") == "3")
    assert any(w.text == "（演奏なし）" for w in m3.findall(".//words"))

    # 不正な --order は終了コード 2
    assert cli.main(["score", str(out_dir), "--reference", str(ref_path), "--order", "3-1"]) == cli.EXIT_BAD_INPUT
    assert cli.main(["score", str(out_dir), "--reference", str(ref_path), "--order", "99"]) == cli.EXIT_BAD_INPUT
    assert cli.main(["score", str(out_dir), "--reference", str(ref_path), "--order", ""]) == cli.EXIT_BAD_INPUT
    assert cli.main(["score", str(out_dir), "--order", "1-2"]) == cli.EXIT_BAD_INPUT
