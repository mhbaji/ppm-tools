"""Modul Kemiskinan: indikator tahunan standar (KMS-01..08) dan datanya dari Indikator Pembangunan.

Capaian tahunan (BPS/Susenas) dan targetnya disimpan di tabel Indikator Pembangunan pada dokumen
tematik "Kemiskinan"; modul ini hanya menyiapkan indikatornya dan menyusun data untuk situs publik.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select

from .models import (
    DevelopmentIndicator,
    IndicatorAchievement,
    IndicatorTagging,
    IndicatorTaggingType,
    IndicatorTarget,
    Unit,
)
from .stunting_catalog import MODULES
from .stunting_reports import _number, _thematic_item

MODULE = "poverty"
DOCUMENT_CODE = "KMS"
DOCUMENT_NAME = "Kemiskinan"
DEFAULT_YEARS = (2025, 2029)  # periode RPJMD berjalan; bisa diubah di Indikator Pembangunan

# (kode, nama, satuan, polaritas, definisi). Sumber seluruhnya BPS (Susenas, Maret/September).
STANDARD_INDICATORS = (
    ("KMS-01", "Persentase penduduk miskin", "%", "negatif",
     "Persentase penduduk dengan pengeluaran per kapita per bulan di bawah garis kemiskinan."),
    ("KMS-02", "Jumlah penduduk miskin", "Ribu jiwa", "negatif",
     "Jumlah penduduk dengan pengeluaran per kapita per bulan di bawah garis kemiskinan."),
    ("KMS-03", "Garis kemiskinan", "Rp/kapita/bulan", "netral",
     "Nilai pengeluaran minimum kebutuhan makanan dan non-makanan per kapita per bulan. "
     "Naik mengikuti inflasi, sehingga hanya sebagai informasi (tidak dinilai)."),
    ("KMS-04", "Indeks kedalaman kemiskinan (P1)", "Indeks", "negatif",
     "Rata-rata kesenjangan pengeluaran penduduk miskin terhadap garis kemiskinan."),
    ("KMS-05", "Indeks keparahan kemiskinan (P2)", "Indeks", "negatif",
     "Gambaran penyebaran pengeluaran di antara penduduk miskin."),
    ("KMS-06", "Jumlah penduduk miskin ekstrem", "Ribu jiwa", "negatif",
     "Jumlah penduduk dengan pengeluaran per kapita di bawah garis kemiskinan ekstrem."),
    ("KMS-07", "Persentase penduduk miskin ekstrem", "%", "negatif",
     "Persentase penduduk dengan pengeluaran per kapita di bawah garis kemiskinan ekstrem."),
    ("KMS-08", "Gini rasio", "Indeks", "negatif",
     "Ukuran ketimpangan pengeluaran penduduk (0 = merata, 1 = timpang)."),
)
DATA_SOURCE = "BPS (Susenas)"


def _unit_id(session, name: str) -> int:
    unit = session.scalar(select(Unit).where(func.lower(Unit.name) == name.lower()))
    if unit is None:
        unit = Unit(name=name)
        session.add(unit)
        session.flush()
    return unit.id


def setup_indicators(session, year_start: int = DEFAULT_YEARS[0], year_end: int = DEFAULT_YEARS[1]) -> dict[str, Any]:
    """Buat (bila belum ada) dokumen tematik Kemiskinan dan 8 indikator standarnya. Idempotent.

    Dokumen yang sudah ada (nama tematik memuat "miskin") dipakai apa adanya; indikator yang
    kodenya sudah ada tidak diubah, hanya dipastikan tercantum di dokumen.
    """
    document = _thematic_item(session, MODULE)
    document_created = document is None
    if document is None:
        document = IndicatorTaggingType(
            code=DOCUMENT_CODE, name=DOCUMENT_NAME, category="tematik",
            year_start=year_start, year_end=year_end,
            description="Indikator kemiskinan tahunan (BPS) untuk situs Kemiskinan.",
        )
        session.add(document)
        session.flush()
    created, linked = [], []
    existing_links = {
        indicator_id for (indicator_id,) in session.execute(
            select(IndicatorTagging.indicator_id).where(IndicatorTagging.tagging_type_id == document.id)
        )
    }
    for order, (code, name, unit, polarity, definition) in enumerate(STANDARD_INDICATORS, start=1):
        indicator = session.scalar(select(DevelopmentIndicator).where(DevelopmentIndicator.code == code))
        if indicator is None:
            indicator = DevelopmentIndicator(
                code=code, name=name, unit_id=_unit_id(session, unit), level="daerah",
                polarity=polarity, definition=definition, data_source=DATA_SOURCE,
            )
            session.add(indicator)
            session.flush()
            created.append(code)
        if indicator.id not in existing_links:
            session.add(IndicatorTagging(indicator_id=indicator.id, tagging_type_id=document.id, sort_order=order))
            linked.append(code)
    return {
        "document": {"code": document.code, "name": document.name,
                     "year_start": document.year_start, "year_end": document.year_end},
        "document_created": document_created,
        "created": created,
        "linked": linked,
    }


def _indicator_rows(session):
    document = _thematic_item(session, MODULE)
    if document is None:
        return None, []
    rows = session.execute(
        select(DevelopmentIndicator, Unit.name)
        .join(IndicatorTagging, IndicatorTagging.indicator_id == DevelopmentIndicator.id)
        .join(Unit, Unit.id == DevelopmentIndicator.unit_id)
        .where(IndicatorTagging.tagging_type_id == document.id)
        .order_by(IndicatorTagging.sort_order, DevelopmentIndicator.code)
    ).all()
    return document, rows


def annual_data(session) -> dict[str, Any]:
    """Seri tahunan semua indikator dokumen Kemiskinan: capaian dan target per tahun."""
    document, rows = _indicator_rows(session)
    if document is None or not rows:
        return {"ready": False, "document": None, "years": [], "indicators": []}
    ids = [indicator.id for indicator, _ in rows]
    achievements: dict[tuple[int, int], IndicatorAchievement] = {
        (item.indicator_id, item.year): item
        for item in session.scalars(select(IndicatorAchievement).where(IndicatorAchievement.indicator_id.in_(ids)))
    }
    targets: dict[tuple[int, int], IndicatorTarget] = {
        (item.indicator_id, item.year): item
        for item in session.scalars(
            select(IndicatorTarget).where(
                IndicatorTarget.indicator_id.in_(ids), IndicatorTarget.tagging_type_id == document.id
            )
        )
    }
    years = sorted(
        {year for _, year in achievements}
        | {year for _, year in targets},
    )
    indicators = []
    for indicator, unit in rows:
        points = []
        for year in years:
            achievement = achievements.get((indicator.id, year))
            target = targets.get((indicator.id, year))
            has_achievement = achievement is not None and (achievement.value is not None or achievement.text_value)
            has_target = target is not None and (target.value is not None or target.text_value)
            if not has_achievement and not has_target:
                continue
            points.append(
                {
                    "year": year,
                    "value": _number(achievement.value) if has_achievement else None,
                    "text": achievement.text_value if has_achievement else None,
                    "note": achievement.note if has_achievement else None,
                    "target": _number(target.value) if has_target else None,
                    "target_text": target.text_value if has_target else None,
                }
            )
        indicators.append(
            {
                "code": indicator.code, "name": indicator.name, "unit": unit, "polarity": indicator.polarity,
                "definition": indicator.definition, "data_source": indicator.data_source, "points": points,
            }
        )
    return {
        "ready": True,
        "document": {"code": document.code, "name": document.name,
                     "year_start": document.year_start, "year_end": document.year_end},
        "years": years,
        "indicators": indicators,
    }


def _trend(polarity: str, delta: float | None) -> str | None:
    """'better' | 'worse' | 'flat' | None (netral atau tanpa pembanding)."""
    if delta is None or polarity == "netral":
        return None
    if delta == 0:
        return "flat"
    good = delta < 0 if polarity == "negatif" else delta > 0
    return "better" if good else "worse"


def summary_cards(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Kartu dashboard: nilai tahun terakhir tiap indikator, selisih dengan tahun capaian sebelumnya, target."""
    cards = []
    for indicator in data["indicators"]:
        measured = [p for p in indicator["points"] if p["value"] is not None]
        latest = measured[-1] if measured else None
        previous = measured[-2] if len(measured) > 1 else None
        delta = (latest["value"] - previous["value"]) if latest and previous else None
        cards.append(
            {
                "code": indicator["code"], "name": indicator["name"], "unit": indicator["unit"],
                "polarity": indicator["polarity"],
                "year": latest["year"] if latest else None,
                "value": latest["value"] if latest else None,
                "previous_year": previous["year"] if previous else None,
                "previous_value": previous["value"] if previous else None,
                "delta": round(delta, 4) if delta is not None else None,
                "trend": _trend(indicator["polarity"], delta),
                "target": latest["target"] if latest else None,
            }
        )
    return cards


def overview_items(session, year: int) -> dict[str, Any]:
    """Status pengisian 8 indikator untuk panel Kelengkapan admin."""
    data = annual_data(session)
    items = []
    for indicator in data["indicators"]:
        measured = [p for p in indicator["points"] if p["value"] is not None or p["text"]]
        items.append(
            {
                "code": indicator["code"], "name": indicator["name"], "unit": indicator["unit"],
                "polarity": indicator["polarity"],
                "has_value": any(p["year"] == year for p in measured),
                "latest_year": measured[-1]["year"] if measured else None,
            }
        )
    return {"ready": data["ready"], "items": items, "standard_total": len(STANDARD_INDICATORS)}


__all__ = ["MODULES", "setup_indicators", "annual_data", "summary_cards", "overview_items"]
