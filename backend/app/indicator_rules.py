"""Aturan hitung indikator pembangunan: persen capaian, kategori, target efektif.

Keputusan pemilik (dev1, 10-12-2026):
- D5: target per dokumen; bila dokumen tidak mengisi target suatu tahun, dipakai
  target dokumen acuannya pada tahun yang sama (mis. RKPD → RPJMD).
- D8: kategori capaian mengikuti skala evaluasi Permendagri 86/2017; polaritas
  negatif dihitung target ÷ capaian.
- D9: capaian tahunan Renja = capaian periode terakhir yang terisi, karena nilai
  triwulan di data realisasi adalah posisi s.d. periode itu, bukan tambahan.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

# (batas bawah persen, kode, label), diurutkan dari tertinggi.
ACHIEVEMENT_CATEGORIES = (
    (Decimal("91"), "sangat_tinggi", "Sangat tinggi"),
    (Decimal("76"), "tinggi", "Tinggi"),
    (Decimal("66"), "sedang", "Sedang"),
    (Decimal("51"), "rendah", "Rendah"),
    (Decimal("-Infinity"), "sangat_rendah", "Sangat rendah"),
)


def _decimal(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    return None


def achievement_percentage(
    target: object, achievement: object, polarity: str = "positif"
) -> Decimal | None:
    """Persen capaian, atau None bila tidak bisa dihitung.

    Positif: capaian ÷ target × 100. Negatif: target ÷ capaian × 100. Netral: tidak dinilai (None).
    Tidak dihitung bila salah satu nilai kosong/bukan angka atau pembaginya 0.
    """
    if polarity == "netral":
        return None
    target_value = _decimal(target)
    achievement_value = _decimal(achievement)
    if target_value is None or achievement_value is None:
        return None
    if polarity == "negatif":
        numerator, denominator = target_value, achievement_value
    elif polarity == "positif":
        numerator, denominator = achievement_value, target_value
    else:
        raise ValueError(f"Polaritas tidak dikenal: {polarity!r}")
    if denominator == 0:
        return None
    return (numerator / denominator * 100).quantize(Decimal("0.01"))


def achievement_category(percentage: Decimal | None) -> tuple[str, str] | None:
    """(kode, label) kategori Permendagri 86/2017 untuk persen capaian."""
    if percentage is None:
        return None
    for lower_bound, code, label in ACHIEVEMENT_CATEGORIES:
        if percentage >= lower_bound:
            return code, label
    raise AssertionError("tidak terjangkau: batas terakhir -Infinity")


@dataclass(frozen=True)
class EffectiveTarget:
    value: Decimal | None
    text_value: str | None
    inherited: bool  # True bila diambil dari dokumen acuan

    @property
    def is_empty(self) -> bool:
        return self.value is None and not self.text_value


def effective_target(
    own: tuple[object, str | None] | None,
    reference: tuple[object, str | None] | None,
) -> EffectiveTarget:
    """Target dokumen sendiri bila terisi; selain itu target dokumen acuan.

    `own`/`reference` = (nilai angka, teks) atau None bila barisnya tidak ada.
    Baris yang ada tetapi angka dan teksnya kosong dianggap tidak terisi.
    """
    for candidate, inherited in ((own, False), (reference, True)):
        if candidate is None:
            continue
        value, text_value = _decimal(candidate[0]), (candidate[1] or None)
        if value is not None or text_value:
            return EffectiveTarget(value, text_value, inherited)
    return EffectiveTarget(None, None, False)


def latest_period_achievement(
    rows: Iterable[tuple[int, object]],
) -> tuple[int, Decimal] | None:
    """(id periode, capaian) dari periode ber-id tertinggi yang capaiannya terisi."""
    filled = [
        (period_id, value)
        for period_id, raw in rows
        if (value := _decimal(raw)) is not None
    ]
    return max(filled, key=lambda item: item[0]) if filled else None
