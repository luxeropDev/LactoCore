"""Background job handlers for data quality (full-herd rescans run here, never inside a form request)."""
from __future__ import annotations

from app.services.anomalies import detect_anomalies
from app.services.jobs import handler


@handler("quality.rescan")
def rescan_job(db, job, report):
    report(5, "Полная проверка правил качества данных")
    stats = detect_anomalies(db)
    report(95, "Сохранение результатов")
    return stats
