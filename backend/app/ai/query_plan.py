"""Typed query plan — the restricted DSL between the planner (local or LLM-assisted) and the executor.

A plan names an allowlisted dataset and chooses metrics, dimensions, filters, a period, an optional
comparison, sorting and a page. It contains no SQL and no table or column names: every name is a
key into ``app.ai.datasets.DATASETS``, and the executor rejects anything that is not registered there.
``extra="forbid"`` means an unknown field (e.g. ``"sql": ...``) is a validation error, not ignored.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

KEY = r"^[a-z][a-z_]{0,39}$"
Op = Literal["eq", "ne", "in", "not_in", "gt", "gte", "lt", "lte", "between", "is_null", "not_null", "contains", "active_on"]

MAX_LIMIT = 200
MAX_SUBJECT_IDS = 5000


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Filter(_Strict):
    field: str = Field(pattern=KEY)
    op: Op
    value: Any = None


class MetricFilter(_Strict):
    """HAVING-style condition on an aggregated metric; ``dataset_avg`` = the metric over the whole filtered dataset."""
    metric: str = Field(pattern=KEY)
    op: Literal["gt", "gte", "lt", "lte"]
    value: float | Literal["dataset_avg"]


class Sort(_Strict):
    key: str = Field(pattern=KEY)
    direction: Literal["asc", "desc"] = "desc"


class PlanPeriod(_Strict):
    start: date
    end: date
    label: str = Field("", max_length=120)

    @model_validator(mode="after")
    def _order(self):
        if self.end < self.start:
            raise ValueError("конец периода раньше начала")
        if not (2000 <= self.start.year <= 2100 and 2000 <= self.end.year <= 2100):
            raise ValueError("год вне допустимого диапазона")
        return self


class Subject(_Strict):
    """The set of animals a follow-up question refers to («у них», «среди этих коров»)."""
    animal_ids: list[int] | None = Field(None, max_length=MAX_SUBJECT_IDS)
    animal_filters: list[Filter] = Field(default_factory=list, max_length=8)
    label: str = Field("", max_length=160)


class QueryPlan(_Strict):
    dataset: str = Field(pattern=KEY)
    metrics: list[str] = Field(min_length=1, max_length=8)
    dimensions: list[str] = Field(default_factory=list, max_length=2)
    filters: list[Filter] = Field(default_factory=list, max_length=10)
    having: list[MetricFilter] = Field(default_factory=list, max_length=3)
    period: PlanPeriod | None = None
    comparison: Literal["none", "previous_period"] = "none"
    subject: Subject | None = None
    sort: list[Sort] = Field(default_factory=list, max_length=3)
    limit: int = Field(50, ge=1, le=MAX_LIMIT)
    offset: int = Field(0, ge=0, le=10000)

    def short(self) -> dict:
        """Compact form for logs / UI (never contains the full subject id list)."""
        d = self.model_dump(mode="json")
        if d.get("subject") and d["subject"].get("animal_ids") is not None:
            d["subject"]["animal_ids"] = f"{len(self.subject.animal_ids)} ids"
        return d


class PlanError(ValueError):
    """Plan rejected by validation (the message lists every problem found)."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems
