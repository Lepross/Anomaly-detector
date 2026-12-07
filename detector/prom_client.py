"""Тонкий клиент Prometheus HTTP API."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import requests


@dataclass
class Series:
    name: str            # человекочитаемый id серии (по лейблам), "all" если лейблов нет
    labels: dict
    timestamps: np.ndarray
    values: np.ndarray


class PromClient:
    def __init__(self, base_url: str, timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()

    def query_range(self, query: str, start: float, end: float, step: str) -> list[Series]:
        r = self.session.get(
            f"{self.base_url}/api/v1/query_range",
            params={"query": query, "start": start, "end": end, "step": step},
            timeout=self.timeout,
        )
        r.raise_for_status()
        payload = r.json()
        if payload.get("status") != "success":
            raise RuntimeError(f"Prometheus error: {payload}")

        out = []
        for item in payload["data"]["result"]:
            ts = np.array([float(t) for t, _ in item["values"]])
            vals = np.array([float(v) for _, v in item["values"]])
            ok = np.isfinite(vals)  # выкидываем NaN/Inf
            labels = {k: v for k, v in item["metric"].items() if k != "__name__"}
            name = ",".join(f"{k}={v}" for k, v in sorted(labels.items())) or "all"
            out.append(Series(name, labels, ts[ok], vals[ok]))
        return out
