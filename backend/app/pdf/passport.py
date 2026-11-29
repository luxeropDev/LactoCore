"""Printable animal passport (PDF) and QR code generation."""
from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path
from typing import Any

import qrcode
from qrcode.image.pil import PilImage
from reportlab.graphics.charts.lineplots import LinePlot
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.core.config import get_settings

FONT_DIR = Path(__file__).parent / "fonts"
_registered = False

INK = colors.HexColor("#16181A")
MUTED = colors.HexColor("#6B6F73")
LINE = colors.HexColor("#E3E5E2")
ACCENT = colors.HexColor("#2F6B4F")
SOFT = colors.HexColor("#F4F5F2")
WARN = colors.HexColor("#9A5B00")


def _fonts():
    global _registered
    if _registered:
        return
    pdfmetrics.registerFont(TTFont("Noto", str(FONT_DIR / "NotoSans-Regular.ttf")))
    pdfmetrics.registerFont(TTFont("Noto-Medium", str(FONT_DIR / "NotoSans-Medium.ttf")))
    pdfmetrics.registerFont(TTFont("Noto-Bold", str(FONT_DIR / "NotoSans-Bold.ttf")))
    pdfmetrics.registerFontFamily("Noto", normal="Noto", bold="Noto-Bold", italic="Noto", boldItalic="Noto-Bold")
    _registered = True


def verify_url(token: str) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/verify/{token}"


def qr_png(data: str, box: int = 8) -> bytes:
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=box, border=2)
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(image_factory=PilImage, fill_color="#16181A", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _styles():
    _fonts()
    base = dict(fontName="Noto", textColor=INK, leading=12, fontSize=8.6, alignment=TA_LEFT)
    return {
        "brand": ParagraphStyle("brand", **{**base, "fontName": "Noto-Bold", "fontSize": 11, "textColor": ACCENT}),
        "title": ParagraphStyle("title", **{**base, "fontName": "Noto-Bold", "fontSize": 20, "leading": 24}),
        "sub": ParagraphStyle("sub", **{**base, "fontSize": 9.5, "textColor": MUTED, "leading": 13}),
        "h2": ParagraphStyle("h2", **{**base, "fontName": "Noto-Bold", "fontSize": 11.5, "leading": 15, "spaceBefore": 10, "spaceAfter": 5}),
        "body": ParagraphStyle("body", **base),
        "small": ParagraphStyle("small", **{**base, "fontSize": 7.4, "textColor": MUTED, "leading": 9.5}),
        "cell": ParagraphStyle("cell", **{**base, "fontSize": 7.8, "leading": 9.6}),
        "cellh": ParagraphStyle("cellh", **{**base, "fontName": "Noto-Medium", "fontSize": 7.4, "textColor": MUTED, "leading": 9}),
        "label": ParagraphStyle("label", **{**base, "fontSize": 7.4, "textColor": MUTED, "leading": 9}),
        "value": ParagraphStyle("value", **{**base, "fontName": "Noto-Medium", "fontSize": 9.4, "leading": 12}),
        "warn": ParagraphStyle("warn", **{**base, "textColor": WARN}),
    }


def _fmt(s: str | None) -> str:
    if not s:
        return "—"
    try:
        return datetime.fromisoformat(s).strftime("%d.%m.%Y")
    except ValueError:
        return s


def _esc(v: Any) -> str:
    if v is None or v == "":
        return "—"
    return str(v).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _table(st, headers: list[str], rows: list[list[Any]], widths: list[float], empty: str = "Записей нет") -> Any:
    if not rows:
        return Paragraph(empty, st["small"])
    data = [[Paragraph(h, st["cellh"]) for h in headers]] + [[Paragraph(_esc(c), st["cell"]) for c in r] for r in rows]
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, LINE),
        ("LINEBELOW", (0, 1), (-1, -1), 0.3, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]))
    return t


def _kv_grid(st, pairs: list[tuple[str, Any]], cols: int = 3, width: float = 180 * mm) -> Table:
    cells = [[Paragraph(k, st["label"]), Paragraph(_esc(v), st["value"])] for k, v in pairs]
    rows = []
    for i in range(0, len(cells), cols):
        chunk = cells[i:i + cols]
        chunk += [[Paragraph("", st["label"]), Paragraph("", st["value"])]] * (cols - len(chunk))
        rows.append([Table([[c[0]], [c[1]]], colWidths=[width / cols - 4]) for c in chunk])
    t = Table(rows, colWidths=[width / cols] * cols)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    return t


def _milk_chart(measurements: list[dict]) -> Drawing | None:
    pts = [(datetime.fromisoformat(m["date"]).toordinal(), m["milk_kg"]) for m in measurements if m["is_valid"] and m["milk_kg"] is not None and m["date"]]
    if len(pts) < 3:
        return None
    dw = Drawing(180 * mm, 48 * mm)
    lp = LinePlot()
    lp.x, lp.y, lp.width, lp.height = 26, 18, 180 * mm - 40, 48 * mm - 30
    lp.data = [pts]
    lp.lines[0].strokeColor = ACCENT
    lp.lines[0].strokeWidth = 1.2
    lp.xValueAxis.labels.fontName = "Noto"
    lp.xValueAxis.labels.fontSize = 6.5
    lp.yValueAxis.labels.fontName = "Noto"
    lp.yValueAxis.labels.fontSize = 6.5
    lp.xValueAxis.strokeColor = LINE
    lp.yValueAxis.strokeColor = LINE
    lp.xValueAxis.labelTextFormat = lambda v: datetime.fromordinal(int(v)).strftime("%m.%y")
    lp.xValueAxis.valueSteps = None
    lp.yValueAxis.valueMin = 0
    dw.add(lp)
    dw.add(String(0, 48 * mm - 8, "Удой по контрольным дойкам, кг", fontName="Noto", fontSize=7, fillColor=MUTED))
    return dw


def build_passport_pdf(p: dict[str, Any]) -> bytes:
    """``p`` is the assembled passport dict (see routes/animals.py: _passport_payload)."""
    st = _styles()
    a = p["animal"]
    buf = io.BytesIO()
    generated = datetime.now().strftime("%d.%m.%Y %H:%M")

    def on_page(canvas, doc):
        canvas.saveState()
        canvas.setFont("Noto", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(15 * mm, 10 * mm, f"LactoCore · Цифровой паспорт КРС · {a.get('inzh') or a.get('inzh_raw') or 'ИНЖ не указан'} · сформирован {generated}")
        canvas.drawRightString(195 * mm, 10 * mm, f"стр. {doc.page}")
        canvas.setStrokeColor(LINE)
        canvas.line(15 * mm, 13 * mm, 195 * mm, 13 * mm)
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=18 * mm,
                            title=f"Паспорт животного {a.get('inzh') or a.get('inventory_number')}", author="LactoCore")
    story: list[Any] = []
    qr = Image(io.BytesIO(qr_png(p["verify_url"], 6)), width=30 * mm, height=30 * mm)
    head = Table([[
        [Paragraph("LactoCore", st["brand"]), Spacer(1, 3), Paragraph(_esc(a.get("name") or "Без клички"), st["title"]),
         Paragraph(f"ИНЖ {_esc(a.get('inzh') or a.get('inzh_raw'))} · инв. № {_esc(a.get('inventory_number'))} · {_esc(a.get('status_label'))}", st["sub"]),
         Spacer(1, 2), Paragraph(_esc(p.get("farm")), st["small"])],
        [qr, Paragraph("Проверка подлинности", st["small"])],
    ]], colWidths=[145 * mm, 35 * mm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (1, 0), (1, 0), "CENTER"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story += [head, Spacer(1, 6)]
    if p.get("is_demo"):
        story.append(Paragraph("Документ сформирован на демонстрационных (синтетических) данных.", st["warn"]))
    story.append(Paragraph("Идентификация и происхождение", st["h2"]))
    father = a.get("father") or {}
    mother = p.get("mother") or {}
    story.append(_kv_grid(st, [
        ("ИНЖ", a.get("inzh") or a.get("inzh_raw")), ("Инвентарный №", a.get("inventory_number")), ("Кличка", a.get("name")),
        ("Пол", a.get("sex_label")), ("Порода", a.get("breed")), ("Дата рождения", _fmt(a.get("birth_date"))),
        ("Возраст", a.get("age")), ("Текущая группа", a.get("group")), ("Статус", a.get("status_label")),
        ("Происхождение", a.get("origin_label")), ("Страна", a.get("origin_country")), ("Дата поступления", _fmt(a.get("arrival_date"))),
        ("Мать", f"{mother.get('name') or '—'} · инв. {mother.get('inventory_number') or a.get('mother_ref_raw') or '—'}" if mother or a.get("mother_ref_raw") else None),
        ("Отец", father.get("name") or a.get("father_ref_raw")), ("Иностранный №", a.get("foreign_id")),
    ]))
    hist_ids = [i for i in a.get("identifiers", []) if i["type"] == "inventory"]
    if len(hist_ids) > 1:
        story.append(Paragraph("История инвентарных номеров: " + "; ".join(f"{i['value']} ({_fmt(i['valid_from'])} – {_fmt(i['valid_to'])})" for i in hist_ids), st["small"]))
    rs = p.get("reproductive_state")
    if rs and rs.get("code") not in ("na", "inactive"):
        story.append(Spacer(1, 3))
        story.append(Paragraph(f"<b>Репродуктивный статус (по данным учёта):</b> {_esc(rs['label'])}{' — ' + _esc(rs['detail']) if rs.get('detail') else ''}", st["body"]))
    if p.get("restrictions"):
        for r in p["restrictions"]:
            story.append(Paragraph(f"<b>Действующее ограничение на молоко:</b> {_esc(r['medication'])}, с {_fmt(r['start_date'])} по {_fmt(r['end_date'])} · {_esc(r['created_by'])}", st["warn"]))

    if p.get("inseminations") is not None:
        story.append(Paragraph("Воспроизводство", st["h2"]))
        story.append(_table(st, ["Дата", "Бык", "Семя", "Техник", "Попытка", "УЗИ", "Результат"],
                            [[_fmt(i["date"]), i["bull"], i["semen_type"], i["technician"], i["attempt_number"], _fmt(i["ultrasound_date"]), i["ultrasound_label"]]
                             for i in p["inseminations"]], [20 * mm, 40 * mm, 26 * mm, 26 * mm, 14 * mm, 20 * mm, 34 * mm]))
    if p.get("calvings") is not None:
        story.append(Paragraph("Отёлы", st["h2"]))
        rows = []
        for c in p["calvings"]:
            calves = ", ".join(f"{'бычок' if x['sex'] == 'M' else 'тёлочка' if x['sex'] == 'F' else '?'}{' ' + str(x['weight_kg']) + ' кг' if x['weight_kg'] else ''}"
                               f"{' (мёртв.)' if x['is_alive'] is False else ''}{' инв. ' + x['inventory_number'] if x['inventory_number'] else ''}" for x in c["calves"])
            rows.append([_fmt(c["date"]), c["lactation_number"], c["course_label"], calves, c["complications"]])
        story.append(_table(st, ["Дата", "Лактация", "Ход отёла", "Приплод", "Осложнения"], rows, [20 * mm, 16 * mm, 26 * mm, 64 * mm, 54 * mm]))
    if p.get("productivity") is not None:
        prod = p["productivity"]
        block = [Paragraph("Продуктивность", st["h2"])]
        block.append(_table(st, ["Лактация", "Доек", "Ср. удой, кг", "Пик, кг", "Жир, %", "Белок, %", "СОМК, тыс./мл", "Период"],
                            [[l["lactation"], l["tests"], l["avg_milk"], l["peak_milk"], l["avg_fat"], l["avg_protein"], l["avg_scc"], f"{_fmt(l['first'])} – {_fmt(l['last'])}"]
                             for l in prod["lactations"]], [16 * mm, 12 * mm, 22 * mm, 16 * mm, 16 * mm, 16 * mm, 24 * mm, 58 * mm]))
        chart = _milk_chart(prod["measurements"])
        if chart:
            block += [Spacer(1, 4), chart]
        story.append(KeepTogether(block))
    if p.get("vet_records") is not None:
        story.append(Paragraph("Ветеринарные сведения", st["h2"]))
        story.append(_table(st, ["Дата", "Диагноз", "Лечение", "Препарат", "Курс", "Ветврач", "Исход"],
                            [[_fmt(v["date"]), v["diagnosis"], v["treatment"], v["medication"], f"{v['duration_days']} дн." if v.get("duration_days") else None,
                              v["veterinarian"], v["outcome"]] for v in p["vet_records"]],
                            [18 * mm, 32 * mm, 36 * mm, 28 * mm, 14 * mm, 26 * mm, 26 * mm]))
    elif p.get("vet_summary"):
        story.append(Paragraph("Ветеринарные сведения", st["h2"]))
        story.append(Paragraph(p["vet_summary"], st["small"]))
    story.append(Paragraph("Вакцинации и ветмероприятия", st["h2"]))
    story.append(_table(st, ["Дата", "Мероприятие", "Препарат", "Охват"],
                        [[_fmt(e["date"]), e["title"], e["product"], "группа " + e["group"] if e.get("group") else "индивидуально"] for e in p.get("vet_events", [])],
                        [20 * mm, 70 * mm, 60 * mm, 30 * mm]))
    story.append(Paragraph("Перемещения", st["h2"]))
    story.append(_table(st, ["Дата", "Из группы", "В группу", "Причина", "Ответственный"],
                        [[_fmt(m["date"]), m["from_group"], m["to_group"], m["reason"], m["responsible"]] for m in p.get("movements", [])],
                        [20 * mm, 36 * mm, 36 * mm, 52 * mm, 36 * mm]))
    if p.get("departures"):
        story.append(Paragraph("Выбытие", st["h2"]))
        story.append(_table(st, ["Дата", "Вид", "Причина", "Покупатель / место", "Масса, кг"],
                            [[_fmt(x["date"]), x["type_label"], x["reason"], x["destination"], x["weight_kg"]] for x in p["departures"]],
                            [20 * mm, 26 * mm, 50 * mm, 60 * mm, 24 * mm]))
    story += [Spacer(1, 10), Paragraph(
        f"Документ сформирован системой LactoCore {generated}. Сведения приведены по данным учёта фермы; пропуски в исходных записях не восполняются. "
        f"QR-код ведёт на страницу проверки с ограниченным набором данных: {p['verify_url']}", st["small"])]
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()


def build_table_pdf(title: str, subtitle: str, headers: list[str], rows: list[list[Any]], widths_mm: list[float], notes: list[str] | None = None) -> bytes:
    """Generic printable report."""
    st = _styles()
    buf = io.BytesIO()
    generated = datetime.now().strftime("%d.%m.%Y %H:%M")

    def on_page(canvas, doc):
        canvas.saveState()
        canvas.setFont("Noto", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(15 * mm, 10 * mm, f"LactoCore · {title} · {generated}")
        canvas.drawRightString(195 * mm, 10 * mm, f"стр. {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=18 * mm, title=title, author="LactoCore")
    story: list[Any] = [Paragraph("LactoCore", st["brand"]), Spacer(1, 2), Paragraph(_esc(title), st["title"]), Paragraph(_esc(subtitle), st["sub"]), Spacer(1, 8)]
    for n in notes or []:
        story.append(Paragraph(_esc(n), st["small"]))
    story.append(Spacer(1, 4))
    story.append(_table(st, headers, rows, [w * mm for w in widths_mm]))
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()
