"""Katalog data tematik (Stunting, Kemiskinan): modul, wilayah awal, metrik per sumber, label.

Nama variabel/kode dalam bahasa Inggris; teks yang tampil ke pengguna dalam bahasa Indonesia.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

@dataclass(frozen=True)
class ThematicModule:
    code: str
    label: str
    # Kata kunci (huruf kecil) untuk menebak jenis tagging anggaran dan dokumen tematik
    # Indikator Pembangunan bila admin belum memilih secara eksplisit.
    keyword: str
    admin_path: str
    public_path: str


MODULES = {
    "stunting": ThematicModule("stunting", "Stunting", "stunting", "/admin/tematik/stunting", "/stunting"),
    "poverty": ThematicModule("poverty", "Kemiskinan", "miskin", "/admin/tematik/kemiskinan", "/kemiskinan"),
}
DEFAULT_MODULE = "stunting"

SOURCE_LABELS = {
    "nutrition_monthly": "Status gizi balita (bulanan)",
    "bangda_targets": "Data Sasaran (Bangda)",
    "bangda_support": "Data Pendukung (Bangda)",
    "bangda_services": "Data Capaian Layanan (Bangda)",
    "poverty_bnba": "Rekap DTSEN per kelurahan (triwulanan)",
}
SEMESTER_SOURCES = ("bangda_targets", "bangda_support", "bangda_services")
# Sumber per modul.
MODULE_SOURCES = {
    "stunting": ("nutrition_monthly", *SEMESTER_SOURCES),
    "poverty": ("poverty_bnba",),
}
QUARTER_NAMES = ("Triwulan I", "Triwulan II", "Triwulan III", "Triwulan IV")
MONTH_NAMES = (
    "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
)
FILE_ROLE_LABELS = {
    "source_data": "File sumber data",
    "official_pdf": "PDF resmi",
    "document": "Dokumen",
}
DOCUMENT_CATEGORIES = {
    "regulasi": "Regulasi",
    "laporan": "Laporan",
    "data": "Data",
    "lainnya": "Lainnya",
}


def period_label(period_type: str, period: int, year: int) -> str:
    if period_type == "month":
        return f"{MONTH_NAMES[period - 1]} {year}"
    if period_type == "quarter":
        return f"{QUARTER_NAMES[period - 1]} {year}"
    return f"Semester {period} {year}"


def normalize_name(value: str) -> str:
    """Normalisasi nama wilayah untuk pencocokan alias: huruf besar, tanpa awalan & tanda baca."""
    text = re.sub(r"[^A-Z0-9 ]+", " ", str(value or "").upper())
    text = re.sub(r"^\s*(KEL|KELURAHAN|DESA|DS)\s+", "", text)
    return re.sub(r"\s+", "", text)


def normalize_header(value) -> str:
    """Normalisasi teks header: huruf kecil, tanda baca jadi spasi tunggal."""
    text = str(value or "").lower().replace("\n", " ")
    text = re.sub(r"[^a-z0-9%/ ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------------------
# Wilayah Kota Tegal: (kode kecamatan, nama, [(kode kelurahan, nama, puskesmas)]).
# Kode disimpan berawalan kec-/kel- (nama Margadana dipakai kecamatan dan kelurahan).
# ---------------------------------------------------------------------------
REGION_SEED = (
    ("tegal-selatan", "Tegal Selatan", (
        ("kalinyamat-wetan", "Kalinyamat Wetan", "Bandung"),
        ("bandung", "Bandung", "Bandung"),
        ("debong-kidul", "Debong Kidul", "Bandung"),
        ("tunon", "Tunon", "Bandung"),
        ("keturen", "Keturen", "Bandung"),
        ("debong-kulon", "Debong Kulon", "Tegal Selatan"),
        ("debong-tengah", "Debong Tengah", "Tegal Selatan"),
        ("randugunting", "Randugunting", "Tegal Selatan"),
    )),
    ("tegal-timur", "Tegal Timur", (
        ("kejambon", "Kejambon", "Slerok"),
        ("slerok", "Slerok", "Slerok"),
        ("panggung", "Panggung", "Tegal Timur"),
        ("mangkukusuman", "Mangkukusuman", "Tegal Timur"),
        ("mintaragen", "Mintaragen", "Tegal Timur"),
    )),
    ("tegal-barat", "Tegal Barat", (
        ("pesurungan-kidul", "Pesurungan Kidul", "Debong Lor"),
        ("debong-lor", "Debong Lor", "Debong Lor"),
        ("kemandungan", "Kemandungan", "Debong Lor"),
        ("pekauman", "Pekauman", "Debong Lor"),
        ("kraton", "Kraton", "Tegal Barat"),
        ("tegalsari", "Tegalsari", "Tegal Barat"),
        ("muarareja", "Muarareja", "Tegal Barat"),
    )),
    ("margadana", "Margadana", (
        ("margadana", "Margadana", "Margadana"),
        ("kalinyamat-kulon", "Kalinyamat Kulon", "Margadana"),
        ("sumurpanggang", "Sumurpanggang", "Margadana"),
        ("pesurungan-lor", "Pesurungan Lor", "Margadana"),
        ("kaligangsa", "Kaligangsa", "Kaligangsa"),
        ("krandon", "Krandon", "Kaligangsa"),
        ("cabawan", "Cabawan", "Kaligangsa"),
    )),
)


def seed_regions(connection) -> None:
    """Isi wilayah awal bila tabel kosong (idempoten, aman untuk banyak worker)."""
    existing = connection.exec_driver_sql("SELECT count(*) FROM stunting_regions").scalar()
    if existing:
        return
    order = 0
    for district_code, district_name, villages in REGION_SEED:
        order += 1
        connection.exec_driver_sql(
            "INSERT OR IGNORE INTO stunting_regions (level, code, name, sort_order) "
            "VALUES ('district', ?, ?, ?)",
            (f"kec-{district_code}", district_name, order),
        )
        district_id = connection.exec_driver_sql(
            "SELECT id FROM stunting_regions WHERE code = ?", (f"kec-{district_code}",)
        ).scalar()
        for village_code, village_name, health_center in villages:
            order += 1
            connection.exec_driver_sql(
                "INSERT OR IGNORE INTO stunting_regions "
                "(level, code, name, parent_id, health_center, sort_order) "
                "VALUES ('village', ?, ?, ?, ?, ?)",
                (f"kel-{village_code}", village_name, district_id, health_center, order),
            )
            village_id = connection.exec_driver_sql(
                "SELECT id FROM stunting_regions WHERE code = ?", (f"kel-{village_code}",)
            ).scalar()
            connection.exec_driver_sql(
                "INSERT OR IGNORE INTO stunting_region_aliases (region_id, alias) VALUES (?, ?)",
                (village_id, normalize_name(village_name)),
            )


# ---------------------------------------------------------------------------
# Metrik
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Metric:
    code: str
    name: str
    group: str = ""
    # Header di file (ternormalisasi). Bulanan: "grup|sub"; Bangda: teks header utuh.
    headers: tuple[str, ...] = ()
    number: str = ""  # nomor kolom Capaian Layanan ("01".."31")
    kind: str = "count"  # count | binary


NUTRITION_METRICS = (
    Metric("target_children", "Sasaran balita (S)", "", ("|sasaran s", "|sasaran")),
    Metric("wfa_severely_underweight", "Sangat kurang", "BB/U", ("bb/u|sangat kurang",)),
    Metric("wfa_underweight", "Kurang", "BB/U", ("bb/u|kurang",)),
    Metric("wfa_normal", "Berat badan normal", "BB/U", ("bb/u|berat badan normal", "bb/u|normal")),
    Metric("wfa_overweight_risk", "Risiko lebih", "BB/U", ("bb/u|risiko lebih",)),
    Metric("wfa_outlier", "Outlier", "BB/U", ("bb/u|outlier",)),
    Metric("hfa_severely_stunted", "Sangat pendek", "TB/U", ("tb/u|sangat pendek",)),
    Metric("hfa_stunted", "Pendek", "TB/U", ("tb/u|pendek",)),
    Metric("hfa_normal", "Normal", "TB/U", ("tb/u|normal",)),
    Metric("hfa_tall", "Tinggi", "TB/U", ("tb/u|tinggi",)),
    Metric("hfa_outlier", "Outlier", "TB/U", ("tb/u|outlier",)),
    Metric("wfh_severely_wasted", "Gizi buruk", "BB/TB", ("bb/tb|gizi buruk",)),
    Metric("wfh_wasted", "Gizi kurang", "BB/TB", ("bb/tb|gizi kurang",)),
    Metric("wfh_normal", "Normal", "BB/TB", ("bb/tb|normal",)),
    Metric("wfh_overweight_risk", "Risiko gizi lebih", "BB/TB", ("bb/tb|risiko gizi lebih",)),
    Metric("wfh_overweight", "Gizi lebih", "BB/TB", ("bb/tb|gizi lebih",)),
    Metric("wfh_obese", "Obesitas", "BB/TB", ("bb/tb|obesitas",)),
    Metric("measured", "Balita diukur (D)", "", ("|d", "|entry")),
)
# Kolom turunan di file: hanya dipakai untuk cek silang, tidak disimpan.
NUTRITION_CHECK_COLUMNS = {
    "|% d/s": ("ratio", "measured", "target_children"),
    "|%entry": ("ratio", "measured", "target_children"),
    "|% entry": ("ratio", "measured", "target_children"),
    "|underweight": ("sum", ("wfa_severely_underweight", "wfa_underweight")),
    "|%underweight": ("pct", ("wfa_severely_underweight", "wfa_underweight")),
    "|% underweight": ("pct", ("wfa_severely_underweight", "wfa_underweight")),
    "|stunting": ("sum", ("hfa_severely_stunted", "hfa_stunted")),
    "|%stunting": ("pct", ("hfa_severely_stunted", "hfa_stunted")),
    "|% stunting": ("pct", ("hfa_severely_stunted", "hfa_stunted")),
    "|wasting": ("sum", ("wfh_severely_wasted", "wfh_wasted")),
    "|%wasting": ("pct", ("wfh_severely_wasted", "wfh_wasted")),
    "|% wasting": ("pct", ("wfh_severely_wasted", "wfh_wasted")),
}
# Indikator turunan yang ditampilkan (pembilang, penyebut).
NUTRITION_DERIVED = (
    ("stunting", "Stunting (TB/U sangat pendek + pendek)", ("hfa_severely_stunted", "hfa_stunted"), "measured"),
    ("underweight", "Underweight (BB/U sangat kurang + kurang)", ("wfa_severely_underweight", "wfa_underweight"), "measured"),
    ("wasting", "Wasting (BB/TB gizi buruk + gizi kurang)", ("wfh_severely_wasted", "wfh_wasted"), "measured"),
    ("severe_wasting", "Gizi buruk (BB/TB)", ("wfh_severely_wasted",), "measured"),
    ("coverage", "Cakupan penimbangan (D/S)", ("measured",), "target_children"),
)

BANGDA_TARGET_METRICS = (
    Metric("population", "Jumlah penduduk", headers=("jumlah penduduk",)),
    Metric("households", "Jumlah keluarga/rumah tangga", headers=("jumlah keluarga/rumah tangga", "jumlah keluarga rumah tangga")),
    Metric("adolescent_girls", "Jumlah remaja putri", headers=("jumlah remaja putri",)),
    Metric("pregnant_women", "Jumlah ibu hamil", headers=("jumlah ibu hamil",)),
    Metric("postpartum_mothers", "Jumlah ibu nifas", headers=("jumlah ibu nifas",)),
    Metric("prospective_brides", "Jumlah calon pengantin", headers=("jumlah calon pengantin",)),
    Metric("pregnant_kek", "Jumlah ibu hamil KEK", headers=("jumlah ibu hamil kek",)),
    Metric("children_0_5m", "Jumlah anak usia 0-5 bulan", headers=("jumlah anak usia 0 5 bulan",)),
    Metric("children_6_23m", "Jumlah anak usia 6-23 bulan", headers=("jumlah anak usia 6 23 bulan",)),
    Metric("children_24_59m", "Jumlah anak usia 24-59 bulan", headers=("jumlah anak usia 24 59 bulan",)),
    Metric("diarrhea_0_59m", "Kasus diare anak 0-59 bulan", headers=("jumlah kasus diare pada anak usia 0 59 bulan",)),
    Metric("severe_malnutrition_0_23m", "Anak 0-23 bulan gizi buruk", headers=("jumlah anak usia 0 23 bulan gizi buruk",)),
    Metric("malnutrition_0_23m", "Anak 0-23 bulan gizi kurang", headers=("jumlah anak usia 0 23 bulan gizi kurang",)),
    Metric("severe_malnutrition_24_59m", "Anak 24-59 bulan gizi buruk", headers=("jumlah anak usia 24 59 bulan gizi buruk",)),
    Metric("malnutrition_24_59m", "Anak 24-59 bulan gizi kurang", headers=("jumlah anak usia 24 59 bulan gizi kurang",)),
    Metric("children_0_17y", "Anak usia 0-17 tahun", headers=("anak usia 0 17 tahun", "jumlah anak usia 0 17 tahun")),
)

BANGDA_SUPPORT_METRICS = (
    Metric("posyandu", "Posyandu", headers=("jumlah posyandu tiap desa/kelurahan", "jumlah posyandu")),
    Metric("health_centers", "Puskesmas dan Pustu", headers=("jumlah pusat kesehatan masyarakat puskesmas dan puskesmas pembantu pustu",)),
    Metric("clinics", "Klinik kesehatan", headers=("jumlah klinik kesehatan",)),
    Metric("doctors", "Dokter", headers=("jumlah dokter",)),
    Metric("health_cadres", "Kader kesehatan/posyandu", headers=("jumlah kader kader kesehatan atau kader posyandu tiap desa/kelurahan",)),
    Metric("midwives", "Bidan", headers=("jumlah bidan yang ada di desa/kelurahan", "jumlah bidan")),
    Metric("nutrition_officers", "Petugas gizi", headers=("jumlah petugas gizi",)),
    Metric("sanitarians", "Sanitarian", headers=("jumlah sanitarian",)),
    Metric("health_promoters", "Tenaga promosi kesehatan", headers=("jumlah tenaga promosi kesehatan",)),
    Metric("paud_institutions", "Lembaga PAUD", headers=("jumlah lembaga paud",)),
    Metric("junior_high_schools", "SMP/MTs sederajat", headers=("jumlah smp/mts atau yang setara",)),
    Metric("senior_high_schools", "SMA/MA sederajat", headers=("jumlah sma/ma atau yang setara",)),
    Metric("paud_teachers", "Guru PAUD", headers=("jumlah guru paud",)),
)

_SERVICE_NAMES = (
    ("Intervensi spesifik", "Ibu hamil KEK/risiko KEK mendapat tambahan asupan gizi"),
    ("Intervensi spesifik", "Ibu hamil mengonsumsi TTD/MMS minimal 180 tablet"),
    ("Intervensi spesifik", "Ibu hamil mengonsumsi makanan beragam"),
    ("Intervensi spesifik", "Ibu hamil periksa kehamilan (ANC) 6 kali"),
    ("Intervensi spesifik", "Pelayanan KB pascapersalinan dalam 42 hari"),
    ("Intervensi spesifik", "Bayi baru lahir mendapat inisiasi menyusui dini"),
    ("Intervensi spesifik", "Bayi 0-5 bulan mendapat ASI eksklusif"),
    ("Intervensi spesifik", "Anak 6-23 bulan mendapat MP-ASI"),
    ("Intervensi spesifik", "Anak 6-23 bulan masih mendapat ASI"),
    ("Intervensi spesifik", "Baduta gizi buruk mendapat tata laksana gizi buruk"),
    ("Intervensi spesifik", "Baduta dipantau pertumbuhan dan perkembangan"),
    ("Intervensi spesifik", "Baduta gizi kurang mendapat tambahan asupan gizi"),
    ("Intervensi spesifik", "Baduta memperoleh imunisasi rutin lengkap"),
    ("Intervensi spesifik", "Oralit dan zinc untuk baduta (6-23 bulan) diare"),
    ("Intervensi spesifik", "POPM cacingan anak 6-23 bulan"),
    ("Intervensi spesifik", "Balita gizi buruk mendapat tata laksana gizi buruk"),
    ("Intervensi spesifik", "Balita dipantau pertumbuhan dan perkembangan"),
    ("Intervensi spesifik", "Balita gizi kurang mendapat tambahan asupan gizi"),
    ("Intervensi spesifik", "Oralit dan zinc untuk anak 24-59 bulan diare"),
    ("Intervensi spesifik", "Penemuan kasus pneumonia balita"),
    ("Intervensi spesifik", "POPM cacingan pada balita"),
    ("Intervensi spesifik", "Remaja putri mengonsumsi TTD"),
    ("Intervensi spesifik", "Remaja putri diskrining anemia"),
    ("Intervensi sensitif", "Calon pengantin memperoleh pemeriksaan kesehatan"),
    ("Intervensi sensitif", "Calon pengantin mendapat bimbingan perkawinan (pencegahan stunting)"),
    ("Intervensi sensitif", "Rumah tangga dengan akses air minum aman"),
    ("Intervensi sensitif", "Rumah tangga dengan akses sanitasi aman"),
    ("Intervensi sensitif", "Kepemilikan Jaminan Kesehatan Nasional"),
    ("Intervensi sensitif", "Kelompok sasaran didampingi TPK"),
    ("Intervensi sensitif", "Akta kelahiran dan KIA diterbitkan"),
    ("Intervensi sensitif", "Kelurahan dengan program pemanfaatan pekarangan"),
)
BANGDA_SERVICE_METRICS = tuple(
    Metric(
        f"service_{index:02d}",
        name,
        group,
        number=f"{index:02d}",
        kind="binary" if index == 31 else "count",
    )
    for index, (group, name) in enumerate(_SERVICE_NAMES, start=1)
)

# Rekap DTSEN: (kode, nama, teks header grup di file). Semua kecuali Nonaktif menjumlah ke total.
POVERTY_GROUPS = (
    ("d1", "Desil 1", "desil 1"),
    ("d2", "Desil 2", "desil 2"),
    ("d3", "Desil 3", "desil 3"),
    ("d4", "Desil 4", "desil 4"),
    ("d5", "Desil 5", "desil 5"),
    ("d6_10", "Desil 6-10", "desil 6 10"),
    ("unranked", "Belum pemeringkatan", "belum pemeringkatan"),
    ("inactive", "Nonaktif", "nonaktif"),
)
POVERTY_METRICS = tuple(
    Metric(f"dtsen_{code}_{unit}", f"{name} ({label})", name)
    for code, name in (("total", "Jumlah"), *((code, name) for code, name, _ in POVERTY_GROUPS))
    for unit, label in (("households", "keluarga"), ("persons", "individu"))
)

METRICS_BY_SOURCE = {
    "poverty_bnba": POVERTY_METRICS,
    "nutrition_monthly": NUTRITION_METRICS,
    "bangda_targets": BANGDA_TARGET_METRICS,
    "bangda_support": BANGDA_SUPPORT_METRICS,
    "bangda_services": BANGDA_SERVICE_METRICS,
}


def metric_json(metric: Metric) -> dict:
    return {
        "code": metric.code,
        "name": metric.name,
        "group": metric.group,
        "number": metric.number,
        "kind": metric.kind,
    }
