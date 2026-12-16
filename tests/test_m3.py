"""M3: 楽譜化（events.json → MIDI・MusicXML・PDF）と all コマンド。CPU・合成データだけで動く。"""
from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import mido
import pymupdf
import pytest
import soundfile as sf

from folkmusicsplit import cli, notation, separators, settings, taiko
from folkmusicsplit.notation import musicxml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_m1  # noqa: E402
import test_m2  # noqa: E402


def _write_handcrafted(out_dir):
    """右・左・縁打ち・補正・空拍・空小節を含む小さな events.json を書く。"""
    beats = [1.0 + i * 0.5 for i in range(16)]  # 120 BPM、16拍
    # 小節1 (拍0..3):
    #   拍0: C-CC (0, 2, 3) -> 8分 + 16分 + 16分
    #   拍1: A--r (4=left, 6=rim) -> 拍1は左1打 + 縁打ち1打(楽譜には書かない)
    #   拍2: ---- (空)
    #   拍3: ---- (空) -> 拍2〜3で2分休符
    # 小節2 (拍4..7): 全休符（拍7に縁打ちだけ）
    # 小節3 (拍8..11):
    #   拍8: ---c (11*4+3=35: 補正右) -> 8分休符 + 16分休符 + 括弧付き16分
    #   拍9: Ca-- (拍9の0=右, 1=補正左)
    #   拍10: A-A- (拍10の0=左, 2=左)
    #   拍11: R は縁打ちのみ
    raw = [
        {"time": 1.000, "grid": 0, "beat": 0.0, "kind": "right", "velocity": 0.85, "recovered": False},
        {"time": 1.250, "grid": 2, "beat": 0.5, "kind": "right", "velocity": 0.60, "recovered": False},
        {"time": 1.375, "grid": 3, "beat": 0.75, "kind": "right", "velocity": 0.90, "recovered": False},
        {"time": 1.500, "grid": 4, "beat": 1.0, "kind": "left", "velocity": 0.75, "recovered": False},
        {"time": 1.750, "grid": 6, "beat": 1.5, "kind": "rim", "velocity": 0.10, "recovered": False},
        {"time": 4.500, "grid": 28, "beat": 7.0, "kind": "rim", "velocity": 0.05, "recovered": False},
        {"time": 5.375, "grid": 35, "beat": 8.75, "kind": "right", "velocity": 0.15, "recovered": True},
        {"time": 5.500, "grid": 36, "beat": 9.0, "kind": "right", "velocity": 0.80, "recovered": False},
        {"time": 5.625, "grid": 37, "beat": 9.25, "kind": "left", "velocity": 0.15, "recovered": True},
        {"time": 6.000, "grid": 40, "beat": 10.0, "kind": "left", "velocity": 0.50, "recovered": False},
        {"time": 6.250, "grid": 42, "beat": 10.5, "kind": "left", "velocity": 0.70, "recovered": False},
        {"time": 6.500, "grid": 44, "beat": 11.0, "kind": "rim", "velocity": 0.20, "recovered": False},
    ]
    doc = {
        "schema": "folkmusicsplit.events/1",
        "beats": beats,
        "tempo_bpm": 120.0,
        "parts": {
            "taiko": {
                "source": {"stem": "stems/taiko.flac", "video": {"name": "synth_test.mp4"}},
                "counts": {"right": 4, "left": 3, "rim": 3, "recovered": 2},
                "events": raw,
            }
        },
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "events.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return doc


def test_handcrafted_midi_musicxml_and_pdf(tmp_path):
    doc = _write_handcrafted(tmp_path)
    res = notation.score(tmp_path)

    mid_path = tmp_path / "score" / "taiko.mid"
    xml_path = tmp_path / "score" / "taiko.musicxml"
    pdf_path = tmp_path / "score" / "taiko.pdf"
    assert mid_path.exists() and xml_path.exists() and pdf_path.exists()
    assert res["measures"] == 3
    assert res["pages"] >= 1

    # MIDI 検証
    strokes = settings.catalog()["taiko_strokes"]
    r_note = strokes["right"]["midi_note"]
    l_note = strokes["left"]["midi_note"]
    rim_note = strokes["rim"]["midi_note"]

    mid = mido.MidiFile(str(mid_path))
    assert len(mid.tracks) == 2
    for tr in mid.tracks:
        tr.name.encode("latin-1")

    t1_notes = [m for m in mid.tracks[0] if m.type == "note_on" and m.velocity > 0]
    t2_notes = [m for m in mid.tracks[1] if m.type == "note_on" and m.velocity > 0]
    tempos = [m for m in mid.tracks[0] if m.type == "set_tempo"]
    tsigs = [m for m in mid.tracks[0] if m.type == "time_signature"]

    assert len(tempos) == 3 * 4
    assert len(tsigs) == 1 and tsigs[0].numerator == 4 and tsigs[0].denominator == 4
    assert sum(1 for m in t1_notes if m.note == r_note) == 5   # 通常4 + 補正1
    assert sum(1 for m in t1_notes if m.note == l_note) == 4   # 通常3 + 補正1
    assert sum(1 for m in t1_notes if m.velocity == 35) == 2   # 補正2打
    assert all(40 <= m.velocity <= 127 for m in t1_notes if m.velocity != 35)
    assert len(t2_notes) == 3 and all(m.note == rim_note for m in t2_notes)

    # MusicXML 検証
    root = ET.fromstring(xml_path.read_text(encoding="utf-8"))
    assert root.find(".//metronome") is None
    assert root.find(".//clef/sign").text == "percussion"
    words = [w.text or "" for w in root.findall(".//words")]
    assert any("♩ ≈" in w and "（平均）" in w for w in words)

    measures = root.findall(".//part/measure")
    assert len(measures) == 3
    divisions = int(measures[0].find("./attributes/divisions").text)
    assert divisions == 4

    total_notes = 0
    parenthesized = 0
    for m in measures:
        dur_sum = sum(int(d.text) for d in m.findall("./note/duration"))
        assert dur_sum == 4 * divisions
        for n in m.findall("./note"):
            if n.find("rest") is not None:
                continue
            total_notes += 1
            assert n.find("stem").text == "up"
            step = n.find("unpitched/display-step").text
            octave = int(n.find("unpitched/display-octave").text)
            assert (step, octave) in (("C", 5), ("A", 4))
            nh = n.find("notehead")
            if nh is not None and nh.attrib.get("parentheses") == "yes":
                parenthesized += 1

    assert total_notes == 9  # 右5 + 左4（縁打ち3は含まれない）
    assert parenthesized == 2

    # 2小節目は全休符、1小節目の拍2〜3は2分休符
    assert measures[1].find("./note/rest").attrib.get("measure") == "yes"
    assert any(n.find("rest") is not None and n.find("type") is not None and n.find("type").text == "half"
               for n in measures[0].findall("./note"))

    # PDF 検証（A4: 約 595 × 842 pt）
    with pymupdf.open(str(pdf_path)) as pdf:
        assert pdf.page_count == res["pages"]
        for page in pdf:
            assert 593 <= page.rect.width <= 597
            assert 840 <= page.rect.height <= 844


def test_beaming_and_rests():
    # 'C-CC' → 8分 + 16分 + 16分、2本目の連桁が begin / end
    evs = musicxml.beat_events("C-CC")
    assert evs == [("C", 2), ("C", 1), ("C", 1)]
    beams = musicxml.beams_for(evs)
    assert beams[0] == [(1, "begin")]
    assert beams[1] == [(1, "continue"), (2, "begin")]
    assert beams[2] == [(1, "end"), (2, "end")]

    # 単独16分のフック（先頭は forward、後ろは backward）
    evs_fwd = musicxml.beat_events("CC--")
    assert evs_fwd == [("C", 1), ("C", 3)]
    assert musicxml.beams_for(evs_fwd)[0] == [(1, "begin"), (2, "forward hook")]

    evs_bwd = musicxml.beat_events("C--C")
    assert evs_bwd == [("C", 3), ("C", 1)]
    assert musicxml.beams_for(evs_bwd)[1] == [(1, "end"), (2, "backward hook")]

    # 拍頭3つ空 → 8分休符 + 16分休符 + 16分音符
    assert musicxml.beat_events("---C") == [("r", 2), ("r", 1), ("C", 1)]


def test_m2_synthetic_to_score(tmp_path):
    events = test_m2._pattern()
    dur = events[-1][0] + 1.5
    out = tmp_path / "out"
    (out / "stems").mkdir(parents=True)
    sf.write(out / "stems" / "taiko.flac", test_m2._audio(events, dur), test_m2.SR, subtype="PCM_16")
    vid = tmp_path / "v.mkv"
    test_m2._video(events, dur, vid)

    doc = taiko.run(
        out,
        video=str(vid),
        face=f"{test_m2.FACE[0]},{test_m2.FACE[1]},{test_m2.FACE[2]}",
        visible_face="right",
        stick_side="left",
        config={"video": {**taiko.default_config()["taiko"]["video"], "width": test_m2.W}},
    )
    res = notation.score(out)
    assert (out / "score" / "taiko.pdf").exists()

    counts = doc["parts"]["taiko"]["counts"]
    assert res["midi_counts"]["right"] == counts["right"]
    assert res["midi_counts"]["left"] == counts["left"]
    assert res["midi_counts"]["rim"] == counts["rim"]
    assert res["midi_counts"]["recovered"] == counts["recovered"]


def test_cli_score_bad_inputs(tmp_path):
    assert cli.main(["score", str(tmp_path)]) == cli.EXIT_BAD_INPUT

    empty_doc = {
        "schema": "folkmusicsplit.events/1",
        "beats": [0.0, 0.5, 1.0],
        "tempo_bpm": 120.0,
        "parts": {"taiko": {"events": []}},
    }
    (tmp_path / "events.json").write_text(json.dumps(empty_doc), encoding="utf-8")
    assert cli.main(["score", str(tmp_path)]) == cli.EXIT_BAD_INPUT


def test_cli_all_end_to_end_with_fake_separator(tmp_path, monkeypatch):
    src = test_m1._write(tmp_path, test_m1._signal())
    calls: list[str] = []
    monkeypatch.setattr(
        separators,
        "PymssLoader",
        lambda model_dir, device="cuda": (lambda name: test_m1.FakeSep(name, calls)),
    )

    out = tmp_path / "all_out"
    rc = cli.main(["all", str(src), "--out", str(out), "--device", "cpu"])
    assert rc == cli.EXIT_OK
    assert (out / "manifest.json").exists()
    assert (out / "events.json").exists()
    assert (out / "score" / "taiko.mid").exists()
    assert (out / "score" / "taiko.musicxml").exists()
    assert (out / "score" / "taiko.pdf").exists()
