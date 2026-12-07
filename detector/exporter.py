"""Публикация результатов как Prometheus-метрик на :port/metrics."""
from prometheus_client import Gauge, start_http_server

LABELS = ["metric", "series"]


class Exporter:
    def __init__(self, port: int):
        self.score = Gauge("anomaly_score", "Знаковое отклонение в сигмах", LABELS)
        self.value = Gauge("anomaly_value", "Текущее сглаженное значение", LABELS)
        self.low = Gauge("anomaly_expected_low", "Нижняя граница нормы", LABELS)
        self.high = Gauge("anomaly_expected_high", "Верхняя граница нормы", LABELS)
        self.active = Gauge("anomaly_active", "1 если аномалия подтверждена for_points раз подряд", LABELS)
        start_http_server(port)

    def update(self, metric: str, series: str, res, active: bool):
        lbl = {"metric": metric, "series": series}
        self.score.labels(**lbl).set(res.score)
        self.value.labels(**lbl).set(res.value)
        self.low.labels(**lbl).set(res.low)
        self.high.labels(**lbl).set(res.high)
        self.active.labels(**lbl).set(1 if active else 0)
