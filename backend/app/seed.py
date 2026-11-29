"""Initial data: roles, demo users, dictionaries and (optionally) the demo/real workbook import.

Usage:  python -m app.seed            # idempotent; safe to run on every start
        python -m app.seed --import path/to/workbook.xlsx
"""
from __future__ import annotations

import argparse
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select

from app.core.clock import farm_today
from app.core.config import get_settings
from app.core.permissions import ROLE_LABELS, Role
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.etl.demo_workbook import generate_demo_workbook
from app.etl.pipeline import ImportPipeline, build_preview, ensure_dictionaries
from app.etl.reader import read_workbook
from app.models import Animal, ImportJob, MilkRestriction, User, VeterinaryRecord
from app.models import Role as RoleModel
from app.services.audit import audit

log = logging.getLogger("boviid.seed")

DEMO_PASSWORD = "BoviID2026!"
DEMO_USERS = [
    ("zootech", "Айгуль Сапарова", "Главный зоотехник", Role.ZOOTECH),
    ("vet", "Ерлан Жумабаев", "Ветеринарный врач", Role.VET),
    ("operator", "Дмитрий Смирнов", "Оператор фермы", Role.OPERATOR),
    ("manager", "Марат Ахметов", "Руководитель фермы", Role.MANAGER),
]


def seed_roles(db) -> dict:
    roles = {r.code: r for r in db.scalars(select(RoleModel))}
    for r in Role:
        if r.value not in roles:
            roles[r.value] = RoleModel(code=r.value, name=ROLE_LABELS[r])
            db.add(roles[r.value])
    db.flush()
    return roles


def seed_users(db) -> None:
    """Demo accounts (documented password). Only for demo/pilot evaluation environments."""
    roles = seed_roles(db)
    for username, name, position, role in DEMO_USERS:
        if not db.scalar(select(User).where(User.username == username)):
            db.add(User(username=username, full_name=name, position=position, password_hash=hash_password(DEMO_PASSWORD), roles=[roles[role.value]]))
    db.flush()


def create_user(db, username: str, role: str, full_name: str) -> None:
    import getpass
    import os

    if role not in {r.value for r in Role}:
        raise SystemExit(f"Неизвестная роль {role}; допустимо: {', '.join(r.value for r in Role)}")
    username = username.strip().lower()
    if db.scalar(select(User).where(User.username == username)):
        raise SystemExit(f"Пользователь {username} уже существует")
    password = os.environ.get("BOVIID_NEW_PASSWORD") or getpass.getpass("Пароль: ")
    if len(password) < 10:
        raise SystemExit("Пароль должен содержать не менее 10 символов")
    roles = seed_roles(db)
    db.add(User(username=username, full_name=full_name, password_hash=hash_password(password), roles=[roles[role]]))
    audit(db, None, "user.create", "user", None, {"username": username, "role": role, "via": "cli"})
    log.info("user %s (%s) created", username, role)


def import_file(db, path: Path, is_demo: bool) -> None:
    wb = read_workbook(path)
    job = ImportJob(filename=path.name, stored_path=str(path), file_hash=wb.file_hash, file_size=path.stat().st_size, is_demo=is_demo,
                    status="running", preview=build_preview(wb), username="system", started_at=datetime.now(UTC), stage="Начальная загрузка")
    db.add(job)
    db.flush()
    summary = ImportPipeline(db, job, wb, lambda p, s: log.info("import %s%% %s", p, s)).run()
    job.summary, job.status, job.progress, job.stage, job.finished_at = summary, "completed", 100, "Завершено", datetime.now(UTC)
    audit(db, None, "import.run", "import_job", job.id, {"filename": path.name, "totals": summary["totals"], "seed": True})
    log.info("import done: %s", summary["totals"])


def seed_demo_restrictions(db) -> None:
    """Illustrative restrictions for the DEMO dataset only, clearly labelled as such."""
    if db.scalar(select(func.count(MilkRestriction.id))):
        return
    vet = db.scalar(select(User).where(User.username == "vet"))
    recs = db.scalars(select(VeterinaryRecord).join(Animal, Animal.id == VeterinaryRecord.animal_id)
                      .where(Animal.status == "active", VeterinaryRecord.diagnosis_category == "mastitis", VeterinaryRecord.medication.is_not(None))
                      .order_by(VeterinaryRecord.event_date.desc()).limit(3)).all()
    today = farm_today()
    for i, v in enumerate(recs):
        start = today - timedelta(days=2 + i)
        end = today + timedelta(days=[3, 1, 5][i])
        db.add(MilkRestriction(animal_id=v.animal_id, vet_record_id=v.id, medication=v.medication, start_date=start, end_date=end,
                               basis="ДЕМО: пример записи ветврача. Срок указан условно для демонстрации интерфейса и не является ветеринарной рекомендацией.",
                               status="active", created_by_id=vet.id if vet else None, created_by_name=vet.full_name if vet else "Ветврач",
                               history=[{"at": datetime.now(UTC).isoformat(), "by": vet.full_name if vet else "Ветврач", "action": "Установлено (демо)"}]))


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--import", dest="path", help="Импортировать указанную книгу Excel")
    parser.add_argument("--no-demo", action="store_true")
    parser.add_argument("--replace-demo", action="store_true", help="Удалить демо-данные перед импортом реальной книги")
    parser.add_argument("--create-user", nargs=3, metavar=("LOGIN", "ROLE", "FULL_NAME"),
                        help="Создать пользователя (роль: zootech|vet|operator|manager); пароль читается из BOVIID_NEW_PASSWORD или вводится")
    args = parser.parse_args(argv)
    s = get_settings()
    db = SessionLocal()
    try:
        ensure_dictionaries(db)
        seed_roles(db)
        if s.demo_users_enabled:
            seed_users(db)
        db.commit()
        if args.create_user:
            create_user(db, *args.create_user)
            db.commit()
            return
        has_animals = bool(db.scalar(select(func.count(Animal.id))))
        target = args.path or s.seed_import_path
        if target:
            p = Path(target)
            if not p.exists():
                raise SystemExit(f"Файл не найден: {p}")
            from app.etl.reader import file_sha256
            from app.services.dataset import dataset_state, purge_demo

            done = db.scalar(select(ImportJob.id).where(ImportJob.file_hash == file_sha256(p), ImportJob.status == "completed"))
            if done:
                log.info("workbook already imported (job %s) — skipping", done)
            elif dataset_state(db)["has_demo"] and not (args.replace_demo or s.seed_replace_demo):
                log.error("database contains DEMO data; refusing to mix it with a real workbook. "
                          "Use --replace-demo / SEED_REPLACE_DEMO=true (deletes demo data) or 'docker compose down -v'.")
            else:
                if dataset_state(db)["has_demo"]:
                    log.warning("deleting demo data before importing the real workbook: %s", purge_demo(db))
                import_file(db, p, is_demo=False)
                db.commit()
        elif s.seed_demo and not args.no_demo and not has_animals:
            if not s.demo_workbook_path.exists():
                generate_demo_workbook(s.demo_workbook_path)
            import_file(db, s.demo_workbook_path, is_demo=True)
            seed_demo_restrictions(db)
            db.commit()
        if s.ml_train_on_start:
            from app.models import MilkMeasurement, MLModel
            from app.services import jobs

            if not db.scalar(select(func.count(MLModel.id))) and db.scalar(select(func.count(MilkMeasurement.id))):
                j = jobs.enqueue(db, "ml.train", {"deploy_if_passed": True, "reason": "first start"}, None, dedupe_key="ml.train")
                db.commit()
                log.info("queued initial ML training job %s (runs in the background worker)", j.id)
        if s.demo_users_enabled:
            log.info("seed complete; DEMO users enabled: %s (password documented in README)", ", ".join(u[0] for u in DEMO_USERS))
        else:
            log.info("seed complete; demo users disabled — create accounts with: python -m app.seed --create-user LOGIN ROLE 'Full Name'")
    finally:
        db.close()


if __name__ == "__main__":
    main()
