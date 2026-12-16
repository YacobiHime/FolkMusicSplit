"""TaikoScore から 2 トラックの MIDI ファイルを書き出す。"""
from __future__ import annotations

from pathlib import Path

import mido

from ..settings import catalog
from .events import TaikoScore

TICKS_PER_BEAT = 480
SUB_TICKS = TICKS_PER_BEAT // 4
RECOVERED_VELOCITY = 35
RIM_VELOCITY = 50


def _to_track(raw_events: list[tuple[int, int, mido.Message | mido.MetaMessage]]) -> mido.MidiTrack:
    track = mido.MidiTrack()
    raw_events.sort(key=lambda item: (item[0], item[1]))
    last_tick = 0
    for tick, _, msg in raw_events:
        msg.time = tick - last_tick
        last_tick = tick
        track.append(msg)
    return track


def write(score: TaikoScore, path: str | Path) -> dict[str, int]:
    """`score` を MIDI ファイルに書き出し、書き出したノート数などの内訳を返す。"""
    strokes = catalog()["taiko_strokes"]
    right_note = int(strokes["right"]["midi_note"])
    left_note = int(strokes["left"]["midi_note"])
    rim_note = int(strokes["rim"]["midi_note"])

    mid = mido.MidiFile(type=1, ticks_per_beat=TICKS_PER_BEAT)
    ev1: list[tuple[int, int, mido.Message | mido.MetaMessage]] = [
        (0, 0, mido.MetaMessage("track_name", name="Taiko (right/left)")),
        (0, 0, mido.MetaMessage("time_signature", numerator=4, denominator=4)),
        (0, 1, mido.Message("program_change", program=116, channel=0)),
    ]
    ev2: list[tuple[int, int, mido.Message | mido.MetaMessage]] = [
        (0, 0, mido.MetaMessage("track_name", name="Taiko rim")),
        (0, 1, mido.Message("program_change", program=115, channel=1)),
    ]

    counts = {"right": 0, "left": 0, "rim": 0, "recovered": 0, "tempo_changes": 0}
    tick = 0
    for measure in score.measures:
        for beat in measure.beats:
            tempo_us = int(max(100_000, min(16_000_000, round(beat.duration * 1_000_000))))
            ev1.append((tick, 0, mido.MetaMessage("set_tempo", tempo=tempo_us)))
            counts["tempo_changes"] += 1

            for j, ch in enumerate(beat.grid):
                if ch == "-":
                    continue
                note = right_note if ch in ("C", "c") else left_note
                if ch.islower():
                    vel = RECOVERED_VELOCITY
                    counts["recovered"] += 1
                else:
                    raw_v = beat.face_vel[j]
                    v_norm = 0.7 if raw_v is None else min(max(float(raw_v), 0.0), 1.0)
                    vel = int(round(40 + v_norm * 87))
                    if ch == "C":
                        counts["right"] += 1
                    else:
                        counts["left"] += 1
                t_on = tick + j * SUB_TICKS
                ev1.append((t_on, 2, mido.Message("note_on", note=note, velocity=vel, channel=0)))
                ev1.append((t_on + 110, 1, mido.Message("note_off", note=note, velocity=0, channel=0)))

            for j, ch in enumerate(beat.rim_grid):
                if ch != "R":
                    continue
                t_on = tick + j * SUB_TICKS
                ev2.append((t_on, 2, mido.Message("note_on", note=rim_note, velocity=RIM_VELOCITY, channel=1)))
                ev2.append((t_on + 60, 1, mido.Message("note_off", note=rim_note, velocity=0, channel=1)))
                counts["rim"] += 1

            tick += TICKS_PER_BEAT

    mid.tracks.append(_to_track(ev1))
    mid.tracks.append(_to_track(ev2))

    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    mid.save(str(out))
    return counts
