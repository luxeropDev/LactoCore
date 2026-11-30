"""Excel import: upload → preview/validation → confirm → background import → report."""
from __future__ import annotations

import io
import logging
import shutil
import threading
import traceback
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.deps import CurrentUser, client_ip, require
from app.core.permissions import P
from app.db.session import SessionLocal, get_db
from app.etl.demo_workbook import generate_demo_workbook
from app.etl.pipeline import ImportPipeline, build_preview
from app.etl.reader import file_sha256, read_workbook
from app.models import ImportIssue, ImportJob, ImportSourceRecord
from app.services.audit import audit
from app.services.dataset import dataset_state, purge_demo

router = APIRouter(prefix="/api/imports", tags=["import"])
log = logging.getLogger("lactocore.import")
# Cross-process mutual exclusion for imports / dry runs / demo purge: a PostgreSQL transaction-level advisory
# lock taken inside the import transaction (released automatically on commit/rollback, also on a crash).
IMPORT_LOCK_KEY = 0x1AC7_0C0E


def _import_lock(db: Session) -> None:
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": IMPORT_LOCK_KEY})


def job_dict(j: ImportJob, with_preview: bool = True) -> dict:
    return {"id": j.id, "filename": j.filename, "file_hash": j.file_hash, "file_size": j.file_size, "is_demo": j.is_demo, "status": j.status,
            "progress": j.progress, "stage": j.stage, "error": j.error, "username": j.username,
            "created_at": j.created_at.isoformat() if j.created_at else None, "started_at": j.started_at.isoformat() if j.started_at else None,
            "finished_at": j.finished_at.isoformat() if j.finished_at else None,
            "preview": j.preview if with_preview else None, "summary": j.summary}


def _preview_job(db: Session, path: Path, filename: str, current: CurrentUser, is_demo: bool) -> ImportJob:
    try:
        wb = read_workbook(path)
    except Exception as e:
        log.warning("workbook read failed: %s: %s", type(e).__name__, e)
        raise HTTPException(422, "Не удалось прочитать книгу Excel: файл повреждён или имеет неподдерживаемый формат (.xlsx)") from None
    preview = build_preview(wb)
    prev = db.scalars(select(ImportJob).where(ImportJob.file_hash == wb.file_hash, ImportJob.status == "completed")).first()
    if prev:
        preview["already_imported"] = {"job_id": prev.id, "at": prev.finished_at.isoformat() if prev.finished_at else None,
                                       "note": "Этот файл уже импортирован. Повторный импорт безопасен: уже загруженные строки будут пропущены."}
    state = dataset_state(db)
    preview["dataset"] = state
    if is_demo and state["has_real"]:
        preview["can_import"] = False
        preview["blocked_reason"] = "В базе уже есть реальные данные фермы. Демонстрационные данные с ними не смешиваются."
    elif not is_demo and state["has_demo"]:
        preview["requires_demo_replacement"] = True
    job = ImportJob(filename=filename, stored_path=str(path), file_hash=wb.file_hash, file_size=path.stat().st_size, is_demo=is_demo,
                    status="previewed", preview=preview, user_id=current.id, username=current.user.username, stage="Предпросмотр")
    db.add(job)
    db.flush()
    audit(db, current, "import.preview", "import_job", job.id, {"filename": filename, "rows": preview["total_rows"]})
    db.commit()
    return job


@router.post("", status_code=201, summary="Загрузить XLSX и получить предпросмотр")
async def upload(request: Request, file: UploadFile = File(...), db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.IMPORT_RUN))):
    s = get_settings()
    name = Path(file.filename or "upload.xlsx").name
    if not name.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(422, "Поддерживаются только файлы Excel .xlsx")
    s.import_dir.mkdir(parents=True, exist_ok=True)
    tmp = s.import_dir / f"upload-{datetime.now(UTC).strftime('%Y%m%d%H%M%S%f')}.xlsx"
    size = 0
    with open(tmp, "wb") as out:
        while chunk := await file.read(1 << 20):
            size += len(chunk)
            if size > s.max_upload_mb * 1024 * 1024:
                out.close()
                tmp.unlink(missing_ok=True)
                raise HTTPException(413, f"Файл больше {s.max_upload_mb} МБ")
            out.write(chunk)
    with open(tmp, "rb") as f:
        if f.read(4) != b"PK\x03\x04":
            tmp.unlink(missing_ok=True)
            raise HTTPException(422, "Файл не является книгой Excel (.xlsx)")
    final = s.import_dir / f"{file_sha256(tmp)}.xlsx"
    shutil.move(tmp, final)
    return job_dict(_preview_job(db, final, name, current, is_demo=False))


@router.post("/demo", status_code=201, summary="Подготовить демонстрационную книгу (синтетические данные)")
def demo(db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.IMPORT_RUN))):
    path = get_settings().demo_workbook_path
    if not path.exists():
        generate_demo_workbook(path)
    return job_dict(_preview_job(db, path, path.name, current, is_demo=True))


def _set(job_id: int, **kw) -> None:
    s = SessionLocal()
    try:
        j = s.get(ImportJob, job_id)
        for k, v in kw.items():
            setattr(j, k, v)
        s.commit()
    finally:
        s.close()


def execute_dry_run(job_id: int) -> None:
    """Runs the real pipeline on the uploaded book inside a transaction that is always rolled back.

    The resulting counts (new / matched / updated / already imported / review / duplicates, identity
    resolution outcomes, errors and warnings) therefore come from exactly the logic a real import uses.
    """
    def put(**kw):
        s = SessionLocal()
        try:
            j = s.get(ImportJob, job_id)
            j.preview = {**(j.preview or {}), "dry_run": {**((j.preview or {}).get("dry_run") or {}), **kw}}
            s.commit()
        finally:
            s.close()

    meta = SessionLocal()
    job = meta.get(ImportJob, job_id)
    path = Path(job.stored_path)
    meta.close()
    db = SessionLocal()
    try:
        _import_lock(db)
        wb = read_workbook(path)
        job = db.get(ImportJob, job_id)
        db.expunge(job)
        summary = ImportPipeline(db, job, wb, dry_run=True).run()
        db.rollback()
        put(state="done", summary=summary, finished_at=datetime.now(UTC).isoformat())
    except Exception as e:
        db.rollback()
        log.error("dry run failed: %s", traceback.format_exc())
        put(state="failed", error=f"{type(e).__name__}: {e}", finished_at=datetime.now(UTC).isoformat())
    finally:
        db.close()


@router.post("/{job_id}/dry-run", summary="Проверочный прогон импорта без записи в базу")
def dry_run(job_id: int, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.IMPORT_RUN))):
    job = db.get(ImportJob, job_id)
    if not job:
        raise HTTPException(404, "Задание не найдено")
    if job.status not in ("previewed", "failed"):
        raise HTTPException(409, f"Задание в статусе «{job.status}»")
    if ((job.preview or {}).get("dry_run") or {}).get("state") == "running":
        return job_dict(job)
    job.preview = {**(job.preview or {}), "dry_run": {"state": "running", "started_at": datetime.now(UTC).isoformat()}}
    db.commit()
    threading.Thread(target=execute_dry_run, args=(job.id,), daemon=True).start()
    return job_dict(job)


def execute_import(job_id: int, actor_id: int | None, replace_demo: bool = False) -> None:
    """Runs in a background thread with its own transaction. All-or-nothing for data rows."""
    meta = SessionLocal()
    job = meta.get(ImportJob, job_id)
    path = Path(job.stored_path)
    meta.close()
    _set(job_id, status="running", started_at=datetime.now(UTC), progress=1, stage="Ожидание очереди импорта", error=None)
    db = SessionLocal()
    try:
        _import_lock(db)
        _set(job_id, stage="Чтение книги")
        wb = read_workbook(path)
        job = db.get(ImportJob, job_id)
        purged = None
        if replace_demo:
            _set(job_id, stage="Удаление демонстрационных данных")
            purged = purge_demo(db)
        pipe = ImportPipeline(db, job, wb, lambda p, st: _set(job_id, progress=max(1, p), stage=st))
        db.expunge(job)  # the pipeline only needs job.id; status is written by _set to avoid row locks
        summary = pipe.run()
        from app.models import User
        from app.services.audit import audit as _audit

        actor = db.get(User, actor_id) if actor_id else None
        if purged is not None:
            summary["purged_demo"] = purged
            _audit(db, actor, "dataset.purge_demo", "import_job", job_id, purged)
        _audit(db, actor, "import.run", "import_job", job_id,
               {"filename": job.filename, "totals": summary["totals"], "anomalies": summary["anomalies"].get("detected")})
        if get_settings().ml_auto_infer_after_import:
            from app.models import MLModel as _M
            from app.services import jobs as _jobs

            if db.scalar(select(func.count(_M.id)).where(_M.status == "deployed")):
                _jobs.enqueue(db, "ml.infer", {"reason": f"import {job_id}"}, actor, dedupe_key="ml.infer:all")
        db.commit()
        _set(job_id, status="completed", progress=100, stage="Завершено", summary=summary, finished_at=datetime.now(UTC))
        try:
            from app.services import jobs as _jobs

            _jobs.notify()
        except Exception:
            log.exception("could not wake job workers")
    except Exception as e:
        db.rollback()
        log.error("import failed: %s", traceback.format_exc())
        _set(job_id, status="failed", stage="Ошибка", error=f"{type(e).__name__}: {e}", finished_at=datetime.now(UTC))
    finally:
        db.close()


@router.post("/{job_id}/run", summary="Подтвердить и запустить импорт")
def run(job_id: int, request: Request, replace_demo: bool = Query(False, description="Удалить демо-данные перед импортом реальной книги"),
        db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.IMPORT_RUN))):
    job = db.get(ImportJob, job_id)
    if not job:
        raise HTTPException(404, "Задание не найдено")
    if job.status not in ("previewed", "failed"):
        raise HTTPException(409, f"Задание в статусе «{job.status}»")
    if not (job.preview or {}).get("can_import"):
        raise HTTPException(422, "Импорт невозможен: не найден лист реестра или обязательные столбцы")
    if db.scalar(select(func.count(ImportJob.id)).where(ImportJob.status.in_(["running", "queued"]))):
        raise HTTPException(409, "Другой импорт уже выполняется")
    state = dataset_state(db)
    if job.is_demo and state["has_real"]:
        raise HTTPException(409, "В базе есть реальные данные фермы — демонстрационная книга не может быть загружена поверх них")
    if not job.is_demo and state["has_demo"]:
        if not replace_demo:
            raise HTTPException(409, "В базе загружены демонстрационные данные. Реальная книга импортируется только после их удаления "
                                     "(подтвердите замену демо-данных).")
        if not current.has(P.SETTINGS_WRITE):
            raise HTTPException(403, "Удалить демонстрационные данные может только руководитель")
    elif replace_demo:
        replace_demo = False
    audit(db, current, "import.confirm", "import_job", job.id, {"replace_demo": replace_demo}, client_ip(request))
    job.status, job.stage, job.progress = "queued", "В очереди", 0
    db.commit()
    threading.Thread(target=execute_import, args=(job.id, current.id, replace_demo), daemon=True).start()
    return job_dict(job)


@router.get("/dataset", summary="Состав данных: демонстрационные и реальные")
def dataset(db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.IMPORT_RUN))):
    return dataset_state(db)


@router.post("/demo/purge", summary="Удалить демонстрационные данные (руководитель)")
def purge(request: Request, db: Session = Depends(get_db), current: CurrentUser = Depends(require(P.SETTINGS_WRITE))):
    if db.scalar(select(func.count(ImportJob.id)).where(ImportJob.status.in_(["running", "queued"]))):
        raise HTTPException(409, "Идёт импорт — дождитесь его завершения")
    _import_lock(db)
    stats = purge_demo(db)
    from app.services.anomalies import detect_anomalies

    detect_anomalies(db)
    audit(db, current, "dataset.purge_demo", "dataset", None, stats, client_ip(request))
    db.commit()
    return {**stats, "dataset": dataset_state(db)}


@router.get("", summary="История импортов")
def list_jobs(db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.IMPORT_RUN))):
    return [job_dict(j, with_preview=False) for j in db.scalars(select(ImportJob).order_by(ImportJob.created_at.desc()).limit(50))]


@router.get("/{job_id}", summary="Статус и результаты задания")
def get_job(job_id: int, db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.IMPORT_RUN))):
    job = db.get(ImportJob, job_id)
    if not job:
        raise HTTPException(404, "Задание не найдено")
    return job_dict(job)


@router.get("/{job_id}/issues", summary="Ошибки и предупреждения импорта")
def issues(job_id: int, level: str | None = None, sheet: str | None = None, page: int = Query(1, ge=1), page_size: int = Query(50, le=500),
           db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.IMPORT_RUN))):
    stmt = select(ImportIssue).where(ImportIssue.job_id == job_id)
    if level:
        stmt = stmt.where(ImportIssue.level == level)
    if sheet:
        stmt = stmt.where(ImportIssue.sheet == sheet)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(ImportIssue.sheet, ImportIssue.row_number).offset((page - 1) * page_size).limit(page_size)).all()
    return {"total": total, "items": [{"id": i.id, "level": i.level, "code": i.code, "sheet": i.sheet, "row": i.row_number, "column": i.column,
                                       "value": i.value, "message": i.message} for i in rows]}


@router.get("/{job_id}/records", summary="Строки, требующие ручной проверки")
def records(job_id: int, status: str = "review", sheet: str | None = None, page: int = Query(1, ge=1), page_size: int = Query(50, le=500),
            db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.IMPORT_RUN))):
    stmt = select(ImportSourceRecord).where(ImportSourceRecord.job_id == job_id, ImportSourceRecord.status == status)
    if sheet:
        stmt = stmt.where(ImportSourceRecord.sheet == sheet)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(ImportSourceRecord.sheet, ImportSourceRecord.row_number).offset((page - 1) * page_size).limit(page_size)).all()
    return {"total": total, "items": [{"id": r.id, "sheet": r.sheet, "row": r.row_number, "status": r.status, "entity_type": r.entity_type,
                                       "entity_id": r.entity_id, "message": r.message, "raw": r.raw} for r in rows]}


@router.get("/{job_id}/report.xlsx", summary="Скачать отчёт об импорте")
def report(job_id: int, db: Session = Depends(get_db), _: CurrentUser = Depends(require(P.IMPORT_RUN))):
    from openpyxl import Workbook
    from openpyxl.styles import Font

    job = db.get(ImportJob, job_id)
    if not job:
        raise HTTPException(404, "Задание не найдено")
    wb = Workbook()
    ws = wb.active
    ws.title = "Сводка"
    ws.append(["Отчёт об импорте LactoCore"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append(["Файл", job.filename])
    ws.append(["SHA-256", job.file_hash])
    ws.append(["Демо-данные", "да" if job.is_demo else "нет"])
    ws.append(["Статус", job.status])
    ws.append(["Начало", job.started_at.isoformat() if job.started_at else ""])
    ws.append(["Окончание", job.finished_at.isoformat() if job.finished_at else ""])
    ws.append(["Пользователь", job.username])
    ws.append([])
    ws.append(["Лист", "Импортировано", "На проверку", "Пропущено (уже было)", "Дубликаты", "Ошибки"])
    for c in ws[ws.max_row]:
        c.font = Font(bold=True)
    for s in (job.summary or {}).get("sheets", []):
        ws.append([s["sheet"], s["imported"], s["review"], s["skipped"], s["duplicates"], s["errors"]])
    an = (job.summary or {}).get("anomalies", {})
    ws.append([])
    ws.append(["Обнаружено аномалий", an.get("detected")])
    for k, v in (an.get("by_severity") or {}).items():
        ws.append([f"  важность: {k}", v])
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 70
    ws2 = wb.create_sheet("Ошибки и предупреждения")
    ws2.append(["Уровень", "Код", "Лист", "Строка", "Столбец", "Значение", "Сообщение"])
    for i in db.scalars(select(ImportIssue).where(ImportIssue.job_id == job_id).order_by(ImportIssue.sheet, ImportIssue.row_number)):
        ws2.append([i.level, i.code, i.sheet, i.row_number, i.column, i.value, i.message])
    ws3 = wb.create_sheet("Строки на проверку")
    ws3.append(["Лист", "Строка", "Статус", "Сущность", "ID", "Причина", "Исходные данные"])
    for r in db.scalars(select(ImportSourceRecord).where(ImportSourceRecord.job_id == job_id, ImportSourceRecord.status.in_(["review", "duplicate"]))
                        .order_by(ImportSourceRecord.sheet, ImportSourceRecord.row_number)):
        ws3.append([r.sheet, r.row_number, r.status, r.entity_type, r.entity_id, r.message, str(r.raw)])
    for w in (ws2, ws3):
        for c in w[1]:
            c.font = Font(bold=True)
        w.freeze_panes = "A2"
        for col, width in zip("ABCDEFG", [12, 24, 18, 8, 20, 30, 80]):
            w.column_dimensions[col].width = width
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="lactocore-import-{job_id}.xlsx"'})
