"""Role-based permissions, defined by business responsibility.

The backend is the source of truth: every route declares the permission it needs and
``require()`` enforces it. The frontend only uses the same matrix to adapt the UI.
"""
from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    ZOOTECH = "zootech"
    VET = "vet"
    OPERATOR = "operator"
    MANAGER = "manager"


ROLE_LABELS = {
    Role.ZOOTECH: "Зоотехник",
    Role.VET: "Ветврач",
    Role.OPERATOR: "Оператор",
    Role.MANAGER: "Руководитель",
}


class P(StrEnum):
    ANIMALS_READ = "animals:read"
    ANIMALS_WRITE = "animals:write"
    PEDIGREE_READ = "pedigree:read"
    REPRO_READ = "reproduction:read"
    REPRO_WRITE = "reproduction:write"
    CALVING_READ = "calvings:read"
    CALVING_WRITE = "calvings:write"
    MILK_READ = "productivity:read"
    MILK_WRITE = "productivity:write"
    VET_READ = "veterinary:read"
    VET_WRITE = "veterinary:write"
    VET_EVENTS_READ = "vet_events:read"
    VET_EVENTS_WRITE = "vet_events:write"
    RESTRICTIONS_READ = "restrictions:read"
    RESTRICTIONS_WRITE = "restrictions:write"
    MOVEMENTS_READ = "movements:read"
    MOVEMENTS_WRITE = "movements:write"
    DEPARTURES_READ = "departures:read"
    DEPARTURES_WRITE = "departures:write"
    DASHBOARD = "dashboard:read"
    ANALYTICS = "analytics:read"
    QUALITY_READ = "quality:read"
    QUALITY_RESOLVE = "quality:resolve"
    IMPORT_RUN = "import:run"
    REPORTS = "reports:read"
    EXPORT = "export:run"
    AUDIT_READ = "audit:read"
    AI_QUERY = "ai:query"
    SETTINGS_WRITE = "settings:write"
    USERS_READ = "users:read"
    ML_READ = "ml:read"
    ML_MANAGE = "ml:manage"  # train / deploy / roll back models
    TASKS_READ = "tasks:read"
    ANIMALS_MERGE = "animals:merge"


_COMMON = {P.ANIMALS_READ, P.DASHBOARD, P.AI_QUERY, P.RESTRICTIONS_READ, P.VET_EVENTS_READ, P.MOVEMENTS_READ, P.TASKS_READ}

ROLE_PERMISSIONS: dict[Role, set[P]] = {
    Role.ZOOTECH: _COMMON
    | {
        P.ANIMALS_WRITE, P.PEDIGREE_READ, P.REPRO_READ, P.REPRO_WRITE, P.CALVING_READ, P.CALVING_WRITE,
        P.MILK_READ, P.MILK_WRITE, P.VET_READ, P.MOVEMENTS_WRITE, P.DEPARTURES_READ, P.DEPARTURES_WRITE,
        P.ANALYTICS, P.QUALITY_READ, P.QUALITY_RESOLVE, P.IMPORT_RUN, P.REPORTS, P.EXPORT, P.ML_READ, P.ANIMALS_MERGE,
    },
    Role.VET: _COMMON
    | {
        P.PEDIGREE_READ, P.REPRO_READ, P.CALVING_READ, P.MILK_READ, P.VET_READ, P.VET_WRITE,
        P.VET_EVENTS_WRITE, P.RESTRICTIONS_WRITE, P.DEPARTURES_READ, P.ANALYTICS, P.QUALITY_READ,
        P.QUALITY_RESOLVE, P.REPORTS, P.EXPORT, P.ML_READ,
    },
    # Operators record day-to-day operational facts but never touch diagnoses or prescriptions.
    Role.OPERATOR: _COMMON | {P.CALVING_READ, P.CALVING_WRITE, P.MILK_READ, P.MILK_WRITE, P.MOVEMENTS_WRITE},
    Role.MANAGER: _COMMON
    | {
        P.PEDIGREE_READ, P.REPRO_READ, P.CALVING_READ, P.MILK_READ, P.VET_READ, P.DEPARTURES_READ,
        P.ANALYTICS, P.QUALITY_READ, P.QUALITY_RESOLVE, P.IMPORT_RUN, P.REPORTS, P.EXPORT, P.AUDIT_READ,
        P.SETTINGS_WRITE, P.USERS_READ, P.ML_READ, P.ML_MANAGE, P.ANIMALS_MERGE,
    },
}

# Veterinarians may resolve anomalies only within their own domain.
QUALITY_CATEGORY_SCOPE: dict[Role, set[str] | None] = {
    Role.ZOOTECH: None,
    Role.MANAGER: None,
    Role.VET: {"veterinary", "productivity", "ml"},
    Role.OPERATOR: set(),
}


def permissions_for(roles: list[str]) -> set[str]:
    perms: set[str] = set()
    for r in roles:
        try:
            perms |= {p.value for p in ROLE_PERMISSIONS[Role(r)]}
        except ValueError:
            continue
    return perms


def can_resolve_category(roles: list[str], category: str) -> bool:
    for r in roles:
        try:
            scope = QUALITY_CATEGORY_SCOPE[Role(r)]
        except (ValueError, KeyError):
            continue
        if scope is None or category in scope:
            return True
    return False
