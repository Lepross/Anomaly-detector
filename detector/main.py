"""Цикл: тянем окно из Prometheus -> считаем коридор -> публикуем метрики и события."""
from __future__ import annotations

import argparse
import json
import logging
import time

import yaml

from .detectors import DETECTORS
from .exporter import Exporter
from .prom_client import PromClient

log = logging.getLogger("detector")


def build_detectors(cfg):
    return [(m, DETECTORS[m["detector"]](**m.get("params", {}))) for m in cfg["metrics"]]


def emit_event(path, kind, metric, series, res):
    """Дописывает событие в JSONL: пригодится для оценки precision/recall и для ИИ-агента."""
    event = {"ts": time.time(), "event": kind, "metric": metric, "series": series,
             "value": res.value, "low": res.low, "high": res.high, "score": res.score}
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")
    except OSError as e:
        # демон важнее журнала событий: не падаем, если файл недоступен
        log.error("не удалось записать событие в %s: %s", path, e)


def process(metric_cfg, detector, cfg, client, exporter, state):
    end = time.time()
    start = end - cfg["window_minutes"] * 60
    try:
        series_list = client.query_range(metric_cfg["query"], start, end, cfg["step"])
    except Exception as e:  # noqa: BLE001 - демон не должен падать из-за одного неудачного запроса
        log.warning("%s: не удалось получить данные: %s", metric_cfg["name"], e)
        return

    for s in series_list:
        res = detector.score(s.values)
        if res is None:
            continue
        key = (metric_cfg["name"], s.name)
        st = state.setdefault(key, {"streak": 0, "active": False})
        st["streak"] = st["streak"] + 1 if res.anomalous else 0
        active = st["streak"] >= cfg["for_points"]

        if active and not st["active"]:
            log.warning("АНОМАЛИЯ [%s %s]: %.4g вне коридора [%.4g, %.4g] (score %.1f)",
                        key[0], key[1], res.value, res.low, res.high, res.score)
            emit_event(cfg["events_file"], "start", key[0], key[1], res)
        elif not active and st["active"]:
            log.info("норма [%s %s]: %.4g", key[0], key[1], res.value)
            emit_event(cfg["events_file"], "end", key[0], key[1], res)
        st["active"] = active

        exporter.update(key[0], key[1], res, active)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="detector/config.yaml")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    with open(args.config) as f:
        cfg = yaml.safe_load(f)

    client = PromClient(cfg["prometheus_url"])
    exporter = Exporter(cfg["exporter_port"])
    detectors = build_detectors(cfg)
    state: dict = {}
    log.info("Старт: %d метрик, метрики детектора на :%d/metrics", len(detectors), cfg["exporter_port"])

    while True:
        t0 = time.time()
        for m, det in detectors:
            process(m, det, cfg, client, exporter, state)
        time.sleep(max(0.0, cfg["interval_seconds"] - (time.time() - t0)))


if __name__ == "__main__":
    main()
