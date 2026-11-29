"""ML lifecycle: model registry, persisted predictions/explanations and specialist feedback.

Artifacts live on disk (``settings.ml_artifact_dir``); the database keeps the registry entry
with everything needed to audit a model: algorithm, feature schema, dataset fingerprint,
data origin (real / synthetic demo), metrics, threshold, gate decision and artifact checksum.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class MLModel(Base):
    __tablename__ = "ml_models"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), index=True)  # yield_forecast | udder_risk | milk_anomaly
    version: Mapped[int] = mapped_column(Integer)
    task: Mapped[str] = mapped_column(String(32))  # regression | classification | anomaly
    algorithm: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), default="training", index=True)
    # training | evaluated | ready | deployed | archived | failed
    data_origin: Mapped[str | None] = mapped_column(String(24))  # real | synthetic_demo | mixed | empty
    dataset: Mapped[dict | None] = mapped_column(JSON)  # rows, animals, period, fingerprint, splits
    feature_schema: Mapped[list | None] = mapped_column(JSON)
    params: Mapped[dict | None] = mapped_column(JSON)  # training configuration (seed, hyper-parameters)
    metrics: Mapped[dict | None] = mapped_column(JSON)
    threshold: Mapped[dict | None] = mapped_column(JSON)
    gate: Mapped[dict | None] = mapped_column(JSON)  # {passed: bool, checks: [...]}
    global_explanation: Mapped[dict | None] = mapped_column(JSON)
    limitations: Mapped[list | None] = mapped_column(JSON)
    dependencies: Mapped[dict | None] = mapped_column(JSON)
    artifact_path: Mapped[str | None] = mapped_column(String(512))
    artifact_sha256: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)
    trained_by: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    trained_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deployed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deployed_by: Mapped[str | None] = mapped_column(String(128))

    __table_args__ = (UniqueConstraint("name", "version", name="uq_ml_model_version"),)


class MLPrediction(Base):
    """One inference result for one animal at one measurement (as-of date)."""

    __tablename__ = "ml_predictions"
    id: Mapped[int] = mapped_column(primary_key=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("ml_models.id", ondelete="CASCADE"), index=True)
    model_name: Mapped[str] = mapped_column(String(64), index=True)
    animal_id: Mapped[int] = mapped_column(ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    measurement_id: Mapped[int | None] = mapped_column(ForeignKey("milk_measurements.id", ondelete="CASCADE"))
    as_of: Mapped[date] = mapped_column(Date, index=True)
    target_date: Mapped[date | None] = mapped_column(Date)
    value: Mapped[float | None] = mapped_column(Float)  # forecast kg / risk score / anomaly score
    lower: Mapped[float | None] = mapped_column(Float)
    upper: Mapped[float | None] = mapped_column(Float)
    flagged: Mapped[bool] = mapped_column(default=False, index=True)
    features: Mapped[dict | None] = mapped_column(JSON)
    explanation: Mapped[dict | None] = mapped_column(JSON)  # {method, base_value, contributions:[...]}
    anomaly_id: Mapped[int | None] = mapped_column(ForeignKey("anomaly_records.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("model_id", "measurement_id", name="uq_ml_prediction_model_measurement"),
        Index("ix_ml_predictions_animal_model", "animal_id", "model_name", "as_of"),
    )


class MLFeedback(Base):
    __tablename__ = "ml_feedback"
    id: Mapped[int] = mapped_column(primary_key=True)
    prediction_id: Mapped[int] = mapped_column(ForeignKey("ml_predictions.id", ondelete="CASCADE"), index=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("ml_models.id", ondelete="CASCADE"), index=True)
    verdict: Mapped[str] = mapped_column(String(24))  # confirmed | false_positive | data_error | unsure
    comment: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    user_name: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
