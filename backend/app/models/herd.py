"""Animals, identifiers and all lifecycle events.

Every event table keeps a reference to its source workbook row (job, sheet, row number,
row hash and the raw values) so the original data is never lost during normalisation.
Events whose animal could not be resolved confidently keep ``animal_id = NULL`` and a
``resolution_status`` that the data-quality center surfaces for manual review.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, declared_attr, mapped_column, relationship

from app.db.session import Base


class SourceMixin:
    """Traceability of a record back to the original workbook row."""

    @declared_attr
    def source_job_id(cls) -> Mapped[int | None]:  # noqa: N805
        return mapped_column(ForeignKey("import_jobs.id", ondelete="SET NULL"), index=True)

    source_sheet: Mapped[str | None] = mapped_column(String(64))
    source_row: Mapped[int | None] = mapped_column(Integer)
    raw: Mapped[dict | None] = mapped_column(JSON)
    created_by_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ResolutionMixin:
    """How the event was linked to an animal."""

    inventory_raw: Mapped[str | None] = mapped_column(String(64))
    inzh_raw: Mapped[str | None] = mapped_column(String(64))
    resolution_status: Mapped[str] = mapped_column(String(24), default="resolved", index=True)
    # resolved | resolved_low | ambiguous | unresolved | manual
    resolution_confidence: Mapped[float | None] = mapped_column(Float)
    resolution_note: Mapped[str | None] = mapped_column(Text)


class Bull(Base, SourceMixin):
    __tablename__ = "bulls"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str | None] = mapped_column(String(48), index=True)
    name: Mapped[str | None] = mapped_column(String(128))
    match_key: Mapped[str | None] = mapped_column(String(128), index=True)
    breed_id: Mapped[int | None] = mapped_column(ForeignKey("breeds.id"))
    country: Mapped[str | None] = mapped_column(String(64))
    notes: Mapped[str | None] = mapped_column(Text)

    @property
    def display_name(self) -> str:
        if self.name and self.code:
            return f"{self.name} ({self.code})"
        return self.name or self.code or "—"


class Animal(Base, SourceMixin):
    __tablename__ = "animals"
    id: Mapped[int] = mapped_column(primary_key=True)
    public_token: Mapped[str] = mapped_column(String(36), unique=True, default=lambda: str(uuid.uuid4()))

    inzh: Mapped[str | None] = mapped_column(String(32), index=True)  # normalised
    inzh_raw: Mapped[str | None] = mapped_column(String(64))
    inzh_status: Mapped[str] = mapped_column(String(16), default="valid", index=True)
    # valid | repaired | malformed | missing | duplicate
    inventory_number: Mapped[str | None] = mapped_column(String(32), index=True)  # current

    name: Mapped[str | None] = mapped_column(String(128), index=True)
    sex: Mapped[str | None] = mapped_column(String(1))  # F | M
    breed_id: Mapped[int | None] = mapped_column(ForeignKey("breeds.id"), index=True)
    breed_raw: Mapped[str | None] = mapped_column(String(64))
    birth_date: Mapped[date | None] = mapped_column(Date, index=True)

    mother_id: Mapped[int | None] = mapped_column(ForeignKey("animals.id", ondelete="SET NULL"), index=True)
    mother_ref_raw: Mapped[str | None] = mapped_column(String(64))
    father_bull_id: Mapped[int | None] = mapped_column(ForeignKey("bulls.id", ondelete="SET NULL"), index=True)
    father_ref_raw: Mapped[str | None] = mapped_column(String(128))

    origin_type: Mapped[str | None] = mapped_column(String(24))  # own | purchase | import
    origin_raw: Mapped[str | None] = mapped_column(String(64))
    origin_country: Mapped[str | None] = mapped_column(String(64))
    foreign_id: Mapped[str | None] = mapped_column(String(64))
    arrival_date: Mapped[date | None] = mapped_column(Date)

    current_group_id: Mapped[int | None] = mapped_column(ForeignKey("technological_groups.id"), index=True)
    group_raw: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    # active | departed | sold | culled | dead | merged
    merged_into_id: Mapped[int | None] = mapped_column(ForeignKey("animals.id", ondelete="SET NULL"), index=True)
    status_raw: Mapped[str | None] = mapped_column(String(64))
    departure_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), onupdate=func.now())

    breed = relationship("Breed", lazy="joined")
    group = relationship("TechGroup", lazy="joined")
    father = relationship("Bull", lazy="joined")
    mother = relationship("Animal", remote_side="Animal.id", foreign_keys=[mother_id], lazy="select")
    identifiers = relationship("AnimalIdentifier", back_populates="animal", lazy="selectin")


class AnimalIdentifier(Base):
    """Historical identifier assignments (inventory numbers are reused over time)."""

    __tablename__ = "animal_identifiers"
    id: Mapped[int] = mapped_column(primary_key=True)
    animal_id: Mapped[int] = mapped_column(ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    id_type: Mapped[str] = mapped_column(String(16))  # inzh | inventory | foreign
    value_raw: Mapped[str | None] = mapped_column(String(64))
    value: Mapped[str] = mapped_column(String(64))
    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str | None] = mapped_column(String(64))
    animal = relationship("Animal", back_populates="identifiers")

    __table_args__ = (Index("ix_animal_identifiers_type_value", "id_type", "value"),)


class Insemination(Base, SourceMixin, ResolutionMixin):
    __tablename__ = "inseminations"
    id: Mapped[int] = mapped_column(primary_key=True)
    animal_id: Mapped[int | None] = mapped_column(ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    event_date: Mapped[date | None] = mapped_column(Date, index=True)
    bull_id: Mapped[int | None] = mapped_column(ForeignKey("bulls.id", ondelete="SET NULL"), index=True)
    bull_raw: Mapped[str | None] = mapped_column(String(128))
    semen_type: Mapped[str | None] = mapped_column(String(32))
    technician: Mapped[str | None] = mapped_column(String(128))
    heat_detection: Mapped[str | None] = mapped_column(String(64))
    attempt_number: Mapped[int | None] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(Text)
    bull = relationship("Bull", lazy="joined")
    ultrasounds = relationship("UltrasoundResult", back_populates="insemination", lazy="selectin")


class UltrasoundResult(Base, SourceMixin):
    __tablename__ = "ultrasound_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    animal_id: Mapped[int | None] = mapped_column(ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    insemination_id: Mapped[int | None] = mapped_column(ForeignKey("inseminations.id", ondelete="CASCADE"), index=True)
    exam_date: Mapped[date | None] = mapped_column(Date, index=True)
    result: Mapped[str | None] = mapped_column(String(24))  # pregnant | open | doubtful
    result_raw: Mapped[str | None] = mapped_column(String(64))
    examiner: Mapped[str | None] = mapped_column(String(128))
    insemination = relationship("Insemination", back_populates="ultrasounds")


class Calving(Base, SourceMixin, ResolutionMixin):
    __tablename__ = "calvings"
    id: Mapped[int] = mapped_column(primary_key=True)
    animal_id: Mapped[int | None] = mapped_column(ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    event_date: Mapped[date | None] = mapped_column(Date, index=True)
    lactation_number: Mapped[int | None] = mapped_column(Integer)
    course: Mapped[str | None] = mapped_column(String(32))  # normal | assisted | difficult | caesarean
    course_raw: Mapped[str | None] = mapped_column(String(64))
    complications: Mapped[str | None] = mapped_column(Text)
    has_complications: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    calf_count: Mapped[int] = mapped_column(Integer, default=1)
    notes: Mapped[str | None] = mapped_column(Text)
    calves = relationship("Calf", back_populates="calving", lazy="selectin", cascade="all, delete-orphan")


class Calf(Base):
    __tablename__ = "calves"
    id: Mapped[int] = mapped_column(primary_key=True)
    calving_id: Mapped[int] = mapped_column(ForeignKey("calvings.id", ondelete="CASCADE"), index=True)
    sex: Mapped[str | None] = mapped_column(String(1))
    sex_raw: Mapped[str | None] = mapped_column(String(32))
    weight_kg: Mapped[float | None] = mapped_column(Float)
    inventory_number: Mapped[str | None] = mapped_column(String(32))
    is_alive: Mapped[bool | None] = mapped_column(Boolean)
    calf_animal_id: Mapped[int | None] = mapped_column(ForeignKey("animals.id", ondelete="SET NULL"))
    source_row: Mapped[int | None] = mapped_column(Integer)
    calving = relationship("Calving", back_populates="calves")


class Lactation(Base):
    """Derived from calvings: lactation N starts at calving N."""

    __tablename__ = "lactations"
    id: Mapped[int] = mapped_column(primary_key=True)
    animal_id: Mapped[int] = mapped_column(ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    number: Mapped[int | None] = mapped_column(Integer)
    calving_id: Mapped[int | None] = mapped_column(ForeignKey("calvings.id", ondelete="CASCADE"))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)


class MilkMeasurement(Base, SourceMixin, ResolutionMixin):
    __tablename__ = "milk_measurements"
    id: Mapped[int] = mapped_column(primary_key=True)
    animal_id: Mapped[int | None] = mapped_column(ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    event_date: Mapped[date | None] = mapped_column(Date, index=True)
    lactation_number: Mapped[int | None] = mapped_column(Integer)
    lactation_number_raw: Mapped[int | None] = mapped_column(Integer)
    days_in_milk: Mapped[int | None] = mapped_column(Integer)
    milk_kg: Mapped[float | None] = mapped_column(Float)
    fat_pct: Mapped[float | None] = mapped_column(Float)
    protein_pct: Mapped[float | None] = mapped_column(Float)
    scc_thousand: Mapped[float | None] = mapped_column(Float)
    is_valid: Mapped[bool] = mapped_column(Boolean, default=True)

    __table_args__ = (Index("ix_milk_animal_date", "animal_id", "event_date"),)


class VeterinaryRecord(Base, SourceMixin, ResolutionMixin):
    __tablename__ = "veterinary_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    animal_id: Mapped[int | None] = mapped_column(ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    event_date: Mapped[date | None] = mapped_column(Date, index=True)
    diagnosis: Mapped[str | None] = mapped_column(String(255), index=True)
    diagnosis_category: Mapped[str | None] = mapped_column(String(48), index=True)
    treatment: Mapped[str | None] = mapped_column(Text)
    medication: Mapped[str | None] = mapped_column(String(255))
    dose: Mapped[str | None] = mapped_column(String(64))
    duration_days: Mapped[int | None] = mapped_column(Integer)
    end_date: Mapped[date | None] = mapped_column(Date)
    veterinarian: Mapped[str | None] = mapped_column(String(128))
    outcome: Mapped[str | None] = mapped_column(String(64))
    notes: Mapped[str | None] = mapped_column(Text)


class VeterinaryEvent(Base, SourceMixin, ResolutionMixin):
    """Vaccinations, planned exams, mass treatments. Scope: animal or group."""

    __tablename__ = "veterinary_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_date: Mapped[date | None] = mapped_column(Date, index=True)
    event_type: Mapped[str] = mapped_column(String(32), index=True)  # vaccination | exam | treatment | test | other
    title: Mapped[str] = mapped_column(String(255))
    product: Mapped[str | None] = mapped_column(String(255))
    scope: Mapped[str] = mapped_column(String(16), default="animal")  # animal | group | herd
    animal_id: Mapped[int | None] = mapped_column(ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    group_id: Mapped[int | None] = mapped_column(ForeignKey("technological_groups.id"), index=True)
    responsible: Mapped[str | None] = mapped_column(String(128))
    animals_count: Mapped[int | None] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(Text)
    group = relationship("TechGroup", lazy="joined")


class MilkRestriction(Base):
    """Verified treatment-related milk withdrawal restriction entered by a veterinarian."""

    __tablename__ = "milk_restrictions"
    id: Mapped[int] = mapped_column(primary_key=True)
    animal_id: Mapped[int] = mapped_column(ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    vet_record_id: Mapped[int | None] = mapped_column(ForeignKey("veterinary_records.id", ondelete="SET NULL"))
    medication: Mapped[str] = mapped_column(String(255))
    start_date: Mapped[date] = mapped_column(Date, index=True)
    end_date: Mapped[date | None] = mapped_column(Date, index=True)
    basis: Mapped[str] = mapped_column(Text)  # instruction / reference used to verify the period
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)  # active | lifted | cancelled
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_by_name: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    closed_by_name: Mapped[str | None] = mapped_column(String(128))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    close_note: Mapped[str | None] = mapped_column(Text)
    history: Mapped[list | None] = mapped_column(JSON)


class GroupMovement(Base, SourceMixin, ResolutionMixin):
    __tablename__ = "group_movements"
    id: Mapped[int] = mapped_column(primary_key=True)
    animal_id: Mapped[int | None] = mapped_column(ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    event_date: Mapped[date | None] = mapped_column(Date, index=True)
    from_group_id: Mapped[int | None] = mapped_column(ForeignKey("technological_groups.id"), index=True)
    to_group_id: Mapped[int | None] = mapped_column(ForeignKey("technological_groups.id"), index=True)
    from_group_raw: Mapped[str | None] = mapped_column(String(64))
    to_group_raw: Mapped[str | None] = mapped_column(String(64))
    responsible: Mapped[str | None] = mapped_column(String(128))
    reason: Mapped[str | None] = mapped_column(Text)
    from_group = relationship("TechGroup", foreign_keys=[from_group_id], lazy="joined")
    to_group = relationship("TechGroup", foreign_keys=[to_group_id], lazy="joined")


class Departure(Base, SourceMixin, ResolutionMixin):
    __tablename__ = "animal_departures"
    id: Mapped[int] = mapped_column(primary_key=True)
    animal_id: Mapped[int | None] = mapped_column(ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    event_date: Mapped[date | None] = mapped_column(Date, index=True)
    departure_type: Mapped[str | None] = mapped_column(String(16), index=True)  # sold | culled | dead | other
    departure_type_raw: Mapped[str | None] = mapped_column(String(64))
    reason: Mapped[str | None] = mapped_column(Text)
    destination: Mapped[str | None] = mapped_column(String(255))
    weight_kg: Mapped[float | None] = mapped_column(Float)
