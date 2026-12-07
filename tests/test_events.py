import json
import logging
from types import SimpleNamespace

from detector.main import emit_event

RES = SimpleNamespace(value=1.0, low=0.0, high=2.0, score=7.5)


def test_emit_event_writes_jsonl_line(tmp_path):
    path = tmp_path / "events.jsonl"
    emit_event(str(path), "start", "cpu_busy", "all", RES)
    emit_event(str(path), "end", "cpu_busy", "all", RES)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert first["event"] == "start"
    assert first["metric"] == "cpu_busy"
    assert first["score"] == 7.5


def test_emit_event_survives_unwritable_path(tmp_path, caplog):
    bad = tmp_path / "no_such_dir" / "events.jsonl"
    with caplog.at_level(logging.ERROR):
        emit_event(str(bad), "start", "cpu_busy", "all", RES)  # не должно бросить
    assert "не удалось записать событие" in caplog.text