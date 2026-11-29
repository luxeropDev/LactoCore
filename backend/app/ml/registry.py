"""Local model registry: versioned artifacts on disk + metadata rows in ``ml_models``.

Layout: ``<ml_artifact_dir>/<name>/v<version>/model.joblib`` and ``manifest.json`` (a copy of the
registry row, so artifacts stay self-describing in backups). Artifacts are verified by SHA-256
before loading. Only a model whose evaluation gate passed can be deployed; deploying archives
the previous version, and an archived validated version can be redeployed (rollback).
"""
from __future__ import annotations

import hashlib
import json
import platform
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import MLModel

MODEL_NAMES = {
    "yield_forecast": "Прогноз удоя на следующий контроль",
    "udder_risk": "Индекс риска для осмотра вымени (ранний сигнал)",
    "milk_anomaly": "Обнаружение аномалий контрольных доек",
}
_cache: dict[int, tuple[str, Any]] = {}
_cache_lock = threading.Lock()  # per-process artifact cache only


class RegistryError(Exception):
    pass


def dependencies() -> dict:
    import lightgbm
    import numpy
    import pandas
    import sklearn

    return {"python": platform.python_version(), "lightgbm": lightgbm.__version__, "scikit-learn": sklearn.__version__,
            "numpy": numpy.__version__, "pandas": pandas.__version__}


def next_version(db: Session, name: str) -> int:
    return (db.scalar(select(func.max(MLModel.version)).where(MLModel.name == name)) or 0) + 1


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def model_dict(m: MLModel, full: bool = True) -> dict:
    out = {"id": m.id, "name": m.name, "title": MODEL_NAMES.get(m.name, m.name), "version": m.version, "task": m.task,
           "algorithm": m.algorithm, "status": m.status, "data_origin": m.data_origin, "metrics": m.metrics, "threshold": m.threshold,
           "gate": m.gate, "limitations": m.limitations, "trained_by": m.trained_by, "error": m.error,
           "created_at": m.created_at.isoformat() if m.created_at else None,
           "trained_at": m.trained_at.isoformat() if m.trained_at else None,
           "deployed_at": m.deployed_at.isoformat() if m.deployed_at else None, "deployed_by": m.deployed_by,
           "dataset": m.dataset}
    if full:
        out.update({"feature_schema": m.feature_schema, "params": m.params, "global_explanation": m.global_explanation,
                    "dependencies": m.dependencies, "artifact_path": m.artifact_path, "artifact_sha256": m.artifact_sha256})
    return out


def save_artifact(m: MLModel, payload: dict) -> None:
    root = Path(get_settings().ml_artifact_dir) / m.name / f"v{m.version}"
    root.mkdir(parents=True, exist_ok=True)
    path = root / "model.joblib"
    joblib.dump(payload, path, compress=3)
    m.artifact_path = str(path)
    m.artifact_sha256 = _sha(path)
    (root / "manifest.json").write_text(json.dumps(model_dict(m), ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def load_artifact(m: MLModel) -> dict:
    if not m.artifact_path:
        raise RegistryError("У модели нет артефакта")
    with _cache_lock:
        hit = _cache.get(m.id)
        if hit and hit[0] == m.artifact_sha256:
            return hit[1]
    path = Path(m.artifact_path)
    if not path.exists():
        raise RegistryError(f"Файл модели не найден: {path}. Восстановите каталог артефактов из резервной копии или переобучите модель.")
    if _sha(path) != m.artifact_sha256:
        raise RegistryError("Контрольная сумма артефакта не совпадает с реестром — загрузка запрещена")
    payload = joblib.load(path)  # only files written by save_artifact in our own artifact dir, checksum-verified
    with _cache_lock:
        _cache[m.id] = (m.artifact_sha256, payload)
    return payload


def deployed(db: Session, name: str) -> MLModel | None:
    return db.scalar(select(MLModel).where(MLModel.name == name, MLModel.status == "deployed").order_by(MLModel.version.desc()).limit(1))


def deploy(db: Session, model_id: int, actor_name: str) -> MLModel:
    m = db.get(MLModel, model_id)
    if not m:
        raise RegistryError("Модель не найдена")
    if m.status == "deployed":
        return m
    if m.status not in ("ready", "archived") or not (m.gate or {}).get("passed"):
        raise RegistryError("Развернуть можно только модель, прошедшую проверку качества (статус «готова»)")
    from app.services.dataset import dataset_state

    if m.data_origin in ("synthetic_demo", "mixed") and dataset_state(db)["has_real"] and not dataset_state(db)["has_demo"]:
        raise RegistryError("Модель обучена на демонстрационных данных и не может обслуживать реальные данные фермы — обучите новую версию")
    load_artifact(m)  # must load and verify before switching
    for cur in db.scalars(select(MLModel).where(MLModel.name == m.name, MLModel.status == "deployed").with_for_update()):
        cur.status = "archived"
    m.status, m.deployed_at, m.deployed_by = "deployed", datetime.now(UTC), actor_name
    db.flush()
    return m


def archive(db: Session, model_id: int) -> MLModel:
    m = db.get(MLModel, model_id)
    if not m:
        raise RegistryError("Модель не найдена")
    if m.status == "training":
        raise RegistryError("Модель ещё обучается")
    m.status = "archived" if (m.gate or {}).get("passed") else ("failed" if m.status == "failed" else "archived")
    db.flush()
    return m
