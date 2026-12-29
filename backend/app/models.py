"""Define SQLAlchemy models for budget and administrative data."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class AdminUser(Base):
    __tablename__ = "admin_users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
    )


class AdminNote(Base):
    __tablename__ = "admin_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)


class Year(Base):
    __tablename__ = "years"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    budget: Mapped[list[BudgetDetail]] = relationship(back_populates="year")
    stages: Mapped[list[Stage]] = relationship(back_populates="year")


class YearMixin:
    year_id: Mapped[int] = mapped_column(
        ForeignKey("years.id"),
        nullable=False,
    )


class MasterMixin(YearMixin):
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)


class Department(MasterMixin, Base):
    __tablename__ = "departments"
    __table_args__ = (UniqueConstraint("code", "year_id"),)

    budget: Mapped[list[BudgetDetail]] = relationship(back_populates="department")
    aliases: Mapped[list[DepartmentAlias]] = relationship(
        back_populates="department",
        cascade="all, delete-orphan",
    )


class DepartmentAlias(Base):
    __tablename__ = "department_aliases"
    __table_args__ = (UniqueConstraint("department_id", "name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    department: Mapped[Department] = relationship(back_populates="aliases")


class OrganizationalUnit(MasterMixin, Base):
    __tablename__ = "organizational_units"
    __table_args__ = (UniqueConstraint("code", "year_id"),)

    budget: Mapped[list[BudgetDetail]] = relationship(back_populates="organizational_unit")


class Affair(MasterMixin, Base):
    __tablename__ = "affairs"
    __table_args__ = (UniqueConstraint("code", "year_id"),)


class AffairField(MasterMixin, Base):
    __tablename__ = "affair_fields"
    __table_args__ = (UniqueConstraint("code", "year_id"),)

    # Induk hierarki (diisi saat impor sub kegiatan; NULL pada data lama yang belum terisi).
    affair_id: Mapped[int | None] = mapped_column(ForeignKey("affairs.id"), index=True)


class Program(MasterMixin, Base):
    __tablename__ = "programs"
    __table_args__ = (UniqueConstraint("code", "year_id"),)

    affair_field_id: Mapped[int | None] = mapped_column(
        ForeignKey("affair_fields.id"), index=True
    )


class Activity(MasterMixin, Base):
    __tablename__ = "activities"
    __table_args__ = (UniqueConstraint("code", "year_id"),)

    program_id: Mapped[int | None] = mapped_column(ForeignKey("programs.id"), index=True)


class Subactivity(MasterMixin, Base):
    __tablename__ = "subactivities"
    __table_args__ = (UniqueConstraint("code", "year_id"),)

    activity_id: Mapped[int | None] = mapped_column(
        ForeignKey("activities.id"), index=True
    )

    budget: Mapped[list[BudgetDetail]] = relationship(back_populates="subactivity")
    taggings: Mapped[list[SubactivityTagging]] = relationship(
        back_populates="subactivity"
    )


class FundingSource(MasterMixin, Base):
    __tablename__ = "funding_sources"
    __table_args__ = (UniqueConstraint("code", "year_id"),)


class Account(MasterMixin, Base):
    __tablename__ = "accounts"
    __table_args__ = (UniqueConstraint("code", "year_id"),)


class PackageGroup(YearMixin, Base):
    __tablename__ = "package_groups"
    __table_args__ = (UniqueConstraint("name", "year_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    budget: Mapped[list[BudgetDetail]] = relationship(
        back_populates="package_group"
    )
    taggings: Mapped[list[SubactivityTagging]] = relationship(
        back_populates="package_group"
    )


class TaggingType(YearMixin, Base):
    __tablename__ = "tagging_types"
    __table_args__ = (
        UniqueConstraint("code", "year_id"),
        UniqueConstraint("name", "year_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    taggings: Mapped[list[SubactivityTagging]] = relationship(
        back_populates="tagging_type"
    )


class Stage(YearMixin, Base):
    __tablename__ = "stages"
    __table_args__ = (
        UniqueConstraint("code", "year_id"),
        UniqueConstraint("name", "year_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    year: Mapped[Year] = relationship(back_populates="stages")
    budget: Mapped[list[BudgetDetail]] = relationship(back_populates="stage")


class JobLevel(Base):
    __tablename__ = "job_levels"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)


class Indicator(Base):
    __tablename__ = "indicators"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)


class Unit(Base):
    __tablename__ = "units"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)


class Period(Base):
    __tablename__ = "periods"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)


class TaggingSubtype(YearMixin, Base):
    """Sub tagging di dalam satu jenis tagging (mis. strategi pada tagging Kemiskinan)."""

    __tablename__ = "tagging_subtypes"
    __table_args__ = (UniqueConstraint("tagging_type_id", "name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tagging_type_id: Mapped[int] = mapped_column(
        ForeignKey("tagging_types.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    tagging_type: Mapped[TaggingType] = relationship()


class SubactivityTaggingSubtype(Base):
    """Penghubung banyak-ke-banyak: satu baris tagging boleh masuk beberapa sub tagging."""

    __tablename__ = "subactivity_tagging_subtypes"

    tagging_id: Mapped[int] = mapped_column(
        ForeignKey("subactivity_taggings.id", ondelete="CASCADE"), primary_key=True
    )
    subtype_id: Mapped[int] = mapped_column(
        ForeignKey("tagging_subtypes.id"), primary_key=True, index=True
    )


class SubactivityTagging(YearMixin, Base):
    __tablename__ = "subactivity_taggings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organizational_unit_id: Mapped[int] = mapped_column(ForeignKey("organizational_units.id"), nullable=False)
    subactivity_id: Mapped[int] = mapped_column(
        ForeignKey("subactivities.id"),
        nullable=False,
    )
    tagging_type_id: Mapped[int] = mapped_column(
        ForeignKey("tagging_types.id"),
        nullable=False,
    )
    package_group_id: Mapped[int | None] = mapped_column(
        ForeignKey("package_groups.id")
    )
    # Terisi bila tagging sampai rekening belanja (lihat tag_scope.py).
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    # Dampak dari file aturan; dipakai unduhan Format OPPKPKE.
    impact: Mapped[str | None] = mapped_column(Text)

    organizational_unit: Mapped[OrganizationalUnit] = relationship()
    subactivity: Mapped[Subactivity] = relationship(back_populates="taggings")
    tagging_type: Mapped[TaggingType] = relationship(back_populates="taggings")
    package_group: Mapped[PackageGroup | None] = relationship(
        back_populates="taggings"
    )


class PerformanceTarget(Base):
    __tablename__ = "performance_targets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organizational_unit_id: Mapped[int] = mapped_column(ForeignKey("organizational_units.id"), nullable=False)
    year_id: Mapped[int] = mapped_column(ForeignKey("years.id"), nullable=False)
    job_id: Mapped[int] = mapped_column(Integer, nullable=False)
    job_level_id: Mapped[int] = mapped_column(
        ForeignKey("job_levels.id"),
        nullable=False,
    )
    indicator_id: Mapped[int] = mapped_column(ForeignKey("indicators.id"), nullable=False)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"), nullable=False)
    target: Mapped[float] = mapped_column(Numeric(20, 4), nullable=False)

    organizational_unit: Mapped[OrganizationalUnit] = relationship()
    year: Mapped[Year] = relationship()
    job_level: Mapped[JobLevel] = relationship()
    indicator: Mapped[Indicator] = relationship()
    unit: Mapped[Unit] = relationship()
    achievement: Mapped[list[PerformanceResult]] = relationship(
        back_populates="performance_target",
        cascade="all, delete-orphan",
    )


class PerformanceResult(Base):
    __tablename__ = "performance_results"
    __table_args__ = (UniqueConstraint("performance_target_id", "period_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    performance_target_id: Mapped[int] = mapped_column(
        ForeignKey("performance_targets.id"),
        nullable=False,
    )
    period_id: Mapped[int] = mapped_column(ForeignKey("periods.id"), nullable=False)
    achievement: Mapped[float | None] = mapped_column(Numeric(20, 4))
    achievement_percentage: Mapped[float | None] = mapped_column(Numeric(12, 4))
    realized_budget: Mapped[float | None] = mapped_column(Numeric(20, 2))
    # Dari laporan e-Monev: target triwulan (T), pagu yang tercantum di laporan,
    # keterangan (Ket) dan tautan bukti dukung.
    target_period: Mapped[float | None] = mapped_column(Numeric(20, 4))
    reported_budget: Mapped[float | None] = mapped_column(Numeric(20, 2))
    note: Mapped[str | None] = mapped_column(Text)
    evidence_url: Mapped[str | None] = mapped_column(Text)

    performance_target: Mapped[PerformanceTarget] = relationship(back_populates="achievement")
    period: Mapped[Period] = relationship()


STRATEGIC_LEVELS = ("tujuan", "sasaran")


class StrategicIndicator(Base):
    """Indikator Tujuan/Sasaran per perangkat daerah dan tahun (laporan e-Monev)."""

    __tablename__ = "strategic_indicators"
    __table_args__ = (
        UniqueConstraint(
            "organizational_unit_id", "year_id", "code", "indicator",
            name="uq_strategic_indicators_scope",
        ),
        CheckConstraint("level IN ('tujuan', 'sasaran')", name="ck_strategic_indicators_level"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organizational_unit_id: Mapped[int] = mapped_column(
        ForeignKey("organizational_units.id"), nullable=False
    )
    year_id: Mapped[int] = mapped_column(ForeignKey("years.id"), nullable=False)
    level: Mapped[str] = mapped_column(Text, nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    goal_name: Mapped[str] = mapped_column(Text, nullable=False)
    indicator: Mapped[str] = mapped_column(Text, nullable=False)
    unit: Mapped[str | None] = mapped_column(Text)
    iku: Mapped[str | None] = mapped_column(Text)
    target: Mapped[float | None] = mapped_column(Numeric(20, 4))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))

    organizational_unit: Mapped[OrganizationalUnit] = relationship()
    results: Mapped[list[StrategicResult]] = relationship(
        back_populates="indicator", cascade="all, delete-orphan"
    )


class StrategicResult(Base):
    __tablename__ = "strategic_results"
    __table_args__ = (UniqueConstraint("strategic_indicator_id", "period_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    strategic_indicator_id: Mapped[int] = mapped_column(
        ForeignKey("strategic_indicators.id", ondelete="CASCADE"), nullable=False
    )
    period_id: Mapped[int] = mapped_column(ForeignKey("periods.id"), nullable=False)
    target_period: Mapped[float | None] = mapped_column(Numeric(20, 4))
    achievement: Mapped[float | None] = mapped_column(Numeric(20, 4))
    achievement_percentage: Mapped[float | None] = mapped_column(Numeric(12, 4))

    indicator: Mapped[StrategicIndicator] = relationship(back_populates="results")


class PerformanceReport(Base):
    """Ringkasan satu laporan e-Monev: tingkat capaian, serapan, catatan, penandatangan."""

    __tablename__ = "performance_reports"
    __table_args__ = (UniqueConstraint("organizational_unit_id", "year_id", "period_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organizational_unit_id: Mapped[int] = mapped_column(
        ForeignKey("organizational_units.id"), nullable=False
    )
    year_id: Mapped[int] = mapped_column(ForeignKey("years.id"), nullable=False)
    period_id: Mapped[int] = mapped_column(ForeignKey("periods.id"), nullable=False)
    goal_percentage: Mapped[float | None] = mapped_column(Numeric(12, 4))
    objective_percentage: Mapped[float | None] = mapped_column(Numeric(12, 4))
    program_percentage: Mapped[float | None] = mapped_column(Numeric(12, 4))
    subactivity_percentage: Mapped[float | None] = mapped_column(Numeric(12, 4))
    absorption_percentage: Mapped[float | None] = mapped_column(Numeric(12, 4))
    total_budget: Mapped[float | None] = mapped_column(Numeric(20, 2))
    total_realization: Mapped[float | None] = mapped_column(Numeric(20, 2))
    driving_factors: Mapped[str | None] = mapped_column(Text)
    inhibiting_factors: Mapped[str | None] = mapped_column(Text)
    follow_up: Mapped[str | None] = mapped_column(Text)
    follow_up_renja: Mapped[str | None] = mapped_column(Text)
    signer_name: Mapped[str | None] = mapped_column(Text)
    signer_id: Mapped[str | None] = mapped_column(Text)
    report_place_date: Mapped[str | None] = mapped_column(Text)
    printed_at: Mapped[str | None] = mapped_column(Text)
    upload_id: Mapped[int | None] = mapped_column(ForeignKey("realization_uploads.id", ondelete="SET NULL"))



# --- Indikator pembangunan (dev1) -------------------------------------------
# Dokumen perencanaan berlaku lintas tahun, sedangkan master SKPD/program
# disimpan per tahun; karena itu PD dan program dirujuk lewat kode, bukan FK.
# Renja tidak disimpan di sini: datanya dibaca dari performance_targets/results.

INDICATOR_TAGGING_CATEGORIES = ("rpjpd", "rpjmd", "rkpd", "renstra", "tematik")
INDICATOR_LEVELS = ("daerah", "perangkat_daerah", "program")
# netral: informasi saja (mis. garis kemiskinan), tidak dinilai baik/buruk dan tanpa persen capaian.
INDICATOR_POLARITIES = ("positif", "negatif", "netral")


def _in_values(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


class IndicatorTaggingType(Base):
    """Jenis tagging indikator: dokumen perencanaan atau tematik, lintas tahun."""

    __tablename__ = "indicator_tagging_types"
    __table_args__ = (
        CheckConstraint(
            _in_values("category", INDICATOR_TAGGING_CATEGORIES),
            name="ck_indicator_tagging_types_category",
        ),
        CheckConstraint(
            "year_start <= year_end", name="ck_indicator_tagging_types_years"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    year_start: Mapped[int] = mapped_column(Integer, nullable=False)
    year_end: Mapped[int] = mapped_column(Integer, nullable=False)
    department_code: Mapped[str | None] = mapped_column(Text)
    # Dokumen acuan target (mis. RKPD → RPJMD); target kosong mengikuti acuan.
    reference_tagging_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("indicator_tagging_types.id", ondelete="SET NULL")
    )
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )

    reference: Mapped[IndicatorTaggingType | None] = relationship(remote_side=[id])
    taggings: Mapped[list[IndicatorTagging]] = relationship(
        back_populates="tagging_type", cascade="all, delete-orphan"
    )
    targets: Mapped[list[IndicatorTarget]] = relationship(
        back_populates="tagging_type", cascade="all, delete-orphan"
    )


class DevelopmentIndicator(Base):
    """Indikator pembangunan tingkat daerah, perangkat daerah, atau program."""

    __tablename__ = "development_indicators"
    __table_args__ = (
        CheckConstraint(
            _in_values("level", INDICATOR_LEVELS),
            name="ck_development_indicators_level",
        ),
        CheckConstraint(
            _in_values("polarity", INDICATOR_POLARITIES),
            name="ck_development_indicators_polarity",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"), nullable=False)
    level: Mapped[str] = mapped_column(Text, nullable=False)
    department_code: Mapped[str | None] = mapped_column(Text)
    program_code: Mapped[str | None] = mapped_column(Text)
    polarity: Mapped[str] = mapped_column(
        Text, nullable=False, default="positif", server_default=text("'positif'")
    )
    definition: Mapped[str | None] = mapped_column(Text)
    data_source: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )

    unit: Mapped[Unit] = relationship()
    taggings: Mapped[list[IndicatorTagging]] = relationship(
        back_populates="indicator", cascade="all, delete-orphan"
    )
    targets: Mapped[list[IndicatorTarget]] = relationship(
        back_populates="indicator", cascade="all, delete-orphan"
    )
    achievements: Mapped[list[IndicatorAchievement]] = relationship(
        back_populates="indicator", cascade="all, delete-orphan"
    )


class IndicatorTagging(Base):
    """Keanggotaan indikator pada satu jenis tagging, dengan label kelompok."""

    __tablename__ = "indicator_taggings"
    __table_args__ = (
        UniqueConstraint(
            "indicator_id", "tagging_type_id", name="uq_indicator_taggings_pair"
        ),
        Index("ix_indicator_taggings_tagging_type", "tagging_type_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    indicator_id: Mapped[int] = mapped_column(
        ForeignKey("development_indicators.id", ondelete="CASCADE"), nullable=False
    )
    tagging_type_id: Mapped[int] = mapped_column(
        ForeignKey("indicator_tagging_types.id", ondelete="CASCADE"), nullable=False
    )
    group_label: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )

    indicator: Mapped[DevelopmentIndicator] = relationship(back_populates="taggings")
    tagging_type: Mapped[IndicatorTaggingType] = relationship(back_populates="taggings")


class IndicatorTarget(Base):
    """Target indikator per dokumen per tahun (angka dan/atau teks)."""

    __tablename__ = "indicator_targets"
    __table_args__ = (
        UniqueConstraint(
            "indicator_id",
            "tagging_type_id",
            "year",
            name="uq_indicator_targets_indicator_tagging_year",
        ),
        Index("ix_indicator_targets_tagging_year", "tagging_type_id", "year"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    indicator_id: Mapped[int] = mapped_column(
        ForeignKey("development_indicators.id", ondelete="CASCADE"), nullable=False
    )
    tagging_type_id: Mapped[int] = mapped_column(
        ForeignKey("indicator_tagging_types.id", ondelete="CASCADE"), nullable=False
    )
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    value: Mapped[float | None] = mapped_column(Numeric(20, 4))
    text_value: Mapped[str | None] = mapped_column(Text)

    indicator: Mapped[DevelopmentIndicator] = relationship(back_populates="targets")
    tagging_type: Mapped[IndicatorTaggingType] = relationship(back_populates="targets")


class IndicatorAchievement(Base):
    """Capaian indikator per tahun; satu nilai untuk semua dokumen."""

    __tablename__ = "indicator_achievements"
    __table_args__ = (
        UniqueConstraint(
            "indicator_id", "year", name="uq_indicator_achievements_indicator_year"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    indicator_id: Mapped[int] = mapped_column(
        ForeignKey("development_indicators.id", ondelete="CASCADE"), nullable=False
    )
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    value: Mapped[float | None] = mapped_column(Numeric(20, 4))
    text_value: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )

    indicator: Mapped[DevelopmentIndicator] = relationship(back_populates="achievements")

class LinkCategory(Base):
    __tablename__ = "link_categories"
    __table_args__ = (
        Index(
            "uq_link_categories_root_name",
            text("lower(name)"),
            unique=True,
            sqlite_where=text("parent_id IS NULL"),
        ),
        Index(
            "uq_link_categories_child_name",
            text("parent_id"),
            text("lower(name)"),
            unique=True,
            sqlite_where=text("parent_id IS NOT NULL"),
        ),
        Index(
            "uq_link_categories_custom_alias",
            text("lower(custom_alias)"),
            unique=True,
            sqlite_where=text("custom_alias IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("link_categories.id"))
    custom_alias: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )

    parent: Mapped[LinkCategory | None] = relationship(
        remote_side="LinkCategory.id",
        back_populates="children",
    )
    children: Mapped[list[LinkCategory]] = relationship(back_populates="parent")
    links: Mapped[list[DirectoryLink]] = relationship(back_populates="category")


class DirectoryLink(Base):
    __tablename__ = "directory_links"
    __table_args__ = (
        Index("ix_directory_links_active_category_published", "is_active", "category_id", "published_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    year_id: Mapped[int | None] = mapped_column(ForeignKey("years.id"))
    category_id: Mapped[int] = mapped_column(
        ForeignKey("link_categories.id"), nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    image_url: Mapped[str | None] = mapped_column(Text)
    icon: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    created_by: Mapped[int] = mapped_column(ForeignKey("admin_users.id"), nullable=False)
    published_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )

    category: Mapped[LinkCategory] = relationship(back_populates="links")
    year: Mapped[Year | None] = relationship()
    creator: Mapped[AdminUser] = relationship()


class RequestEvent(Base):
    __tablename__ = "request_events"
    __table_args__ = (
        UniqueConstraint(
            "event_type",
            "route",
            "resolution",
            "bucket_start",
            name="uq_request_events_bucket",
        ),
        Index(
            "ix_request_events_resolution_time_type",
            "resolution",
            "bucket_start",
            "event_type",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    route: Mapped[str] = mapped_column(Text, nullable=False)
    resolution: Mapped[str] = mapped_column(Text, nullable=False)
    bucket_start: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    request_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )


class MaintenanceRun(Base):
    """Last run time of periodic jobs, shared by all workers (compare-and-set claim)."""

    __tablename__ = "maintenance_runs"

    task: Mapped[str] = mapped_column(Text, primary_key=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime)


class RateLimitBucket(Base):
    """Fixed-window counters shared by all workers; keys are HMAC hashes, never raw IPs."""

    __tablename__ = "rate_limit_buckets"
    __table_args__ = (
        UniqueConstraint(
            "scope",
            "key_hash",
            "window_start",
            name="uq_rate_limit_buckets_window",
        ),
        Index("ix_rate_limit_buckets_window_start", "window_start"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    key_hash: Mapped[str] = mapped_column(Text, nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )


class ShortLink(Base):
    __tablename__ = "short_links"
    __table_args__ = (
        Index("uq_short_links_alias", "alias", unique=True),
        Index("ix_short_links_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    alias: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    target_url: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_source: Mapped[str] = mapped_column(
        Text, nullable=False, default="admin", server_default=text("'admin'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )


class ShortLinkClick(Base):
    __tablename__ = "short_link_clicks"
    __table_args__ = (
        UniqueConstraint(
            "short_link_id",
            "year",
            name="uq_short_link_clicks_link_year",
        ),
        Index("ix_short_link_clicks_year", "year"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    short_link_id: Mapped[int] = mapped_column(
        ForeignKey("short_links.id", ondelete="CASCADE"), nullable=False
    )
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    click_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )


class BudgetDetail(YearMixin, Base):
    __tablename__ = "budget_details"
    __table_args__ = (
        Index(
            "ix_budget_details_year_stage_unit_subactivity_package",
            "year_id",
            "stage_id",
            "organizational_unit_id",
            "subactivity_id",
            "package_group_id",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stage_id: Mapped[int] = mapped_column(ForeignKey("stages.id"), nullable=False)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), nullable=False)
    organizational_unit_id: Mapped[int] = mapped_column(ForeignKey("organizational_units.id"), nullable=False)
    affair_id: Mapped[int] = mapped_column(ForeignKey("affairs.id"), nullable=False)
    affair_field_id: Mapped[int] = mapped_column(
        ForeignKey("affair_fields.id"),
        nullable=False,
    )
    program_id: Mapped[int] = mapped_column(ForeignKey("programs.id"), nullable=False)
    activity_id: Mapped[int] = mapped_column(
        ForeignKey("activities.id"),
        nullable=False,
    )
    subactivity_id: Mapped[int] = mapped_column(
        ForeignKey("subactivities.id"),
        nullable=False,
    )
    funding_source_id: Mapped[int | None] = mapped_column(ForeignKey("funding_sources.id"))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    package_group_id: Mapped[int | None] = mapped_column(
        ForeignKey("package_groups.id")
    )
    budget: Mapped[int | None] = mapped_column(Integer)
    # Dari berkas e-Rekap (kolom TOTAL REALISASI dan KETERANGAN); NULL bila tidak ada.
    realization: Mapped[int | None] = mapped_column(Integer)
    remark: Mapped[str | None] = mapped_column(Text)

    year: Mapped[Year] = relationship(back_populates="budget")
    stage: Mapped[Stage] = relationship(back_populates="budget")
    department: Mapped[Department] = relationship(back_populates="budget")
    organizational_unit: Mapped[OrganizationalUnit] = relationship(back_populates="budget")
    affair: Mapped[Affair] = relationship()
    affair_field: Mapped[AffairField] = relationship()
    program: Mapped[Program] = relationship()
    activity: Mapped[Activity] = relationship()
    subactivity: Mapped[Subactivity] = relationship(back_populates="budget")
    funding_source: Mapped[FundingSource | None] = relationship()
    account: Mapped[Account | None] = relationship()
    package_group: Mapped[PackageGroup | None] = relationship(
        back_populates="budget"
    )


class DatasetInfo(Base):
    __tablename__ = "dataset_info"
    __table_args__ = (UniqueConstraint("year_id", "stage_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    year_id: Mapped[int] = mapped_column(ForeignKey("years.id"), nullable=False)
    stage_id: Mapped[int] = mapped_column(ForeignKey("stages.id"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class ImportMetadata(Base):
    __tablename__ = "import_metadata"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    year_id: Mapped[int] = mapped_column(ForeignKey("years.id"), nullable=False)


class RealizationUpload(Base):
    __tablename__ = "realization_uploads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    original_filename: Mapped[str] = mapped_column(Text, nullable=False)
    stored_filename: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    year_id: Mapped[int] = mapped_column(ForeignKey("years.id"), nullable=False)
    period_id: Mapped[int] = mapped_column(ForeignKey("periods.id"), nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    imported_rows: Mapped[int] = mapped_column(Integer, nullable=False)

    year: Mapped[Year] = relationship()
    period: Mapped[Period] = relationship()


class AdminUpload(Base):
    __tablename__ = "admin_uploads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    original_filename: Mapped[str] = mapped_column(Text, nullable=False)
    file_type: Mapped[str] = mapped_column(Text, nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


def full_budget_detail_statement() -> Any:
    from sqlalchemy import select

    return (
        select(
            BudgetDetail,
            Department.name.label("skpd_name"),
            OrganizationalUnit.name.label("sub_unit_name"),
            Affair.name.label("urusan_name"),
            AffairField.name.label("bidang_urusan_name"),
            Program.name.label("program_name"),
            Activity.name.label("kegiatan_name"),
            Subactivity.name.label("sub_kegiatan_name"),
            FundingSource.name.label("sumber_dana_name"),
            Account.name.label("rekening_name"),
            PackageGroup.name.label("paket_kelompok_name"),
        )
        .join(BudgetDetail.department)
        .join(BudgetDetail.organizational_unit)
        .join(BudgetDetail.affair)
        .join(BudgetDetail.affair_field)
        .join(BudgetDetail.program)
        .join(BudgetDetail.activity)
        .join(BudgetDetail.subactivity)
        .outerjoin(BudgetDetail.funding_source)
        .outerjoin(BudgetDetail.account)
        .outerjoin(BudgetDetail.package_group)
    )


# ---------------------------------------------------------------------------
# Modul data tematik (Stunting, Kemiskinan). Nama tabel tetap `stunting_*` (K7);
# modul dibedakan lewat sumber laporan dan kolom `module`.
# ---------------------------------------------------------------------------

THEMATIC_MODULES = ("stunting", "poverty")

STUNTING_REGION_LEVELS = ("district", "village")
STUNTING_SOURCES = (
    "nutrition_monthly",
    "bangda_targets",
    "bangda_support",
    "bangda_services",
    "poverty_bnba",  # rekap BNBA kemiskinan per kelurahan (triwulanan, file DTSEN)
)
STUNTING_PERIOD_TYPES = ("month", "quarter", "semester")
STUNTING_FILE_ROLES = ("source_data", "official_pdf", "document")


class StuntingRegion(Base):
    """Wilayah untuk data stunting: kecamatan (district) dan kelurahan (village)."""

    __tablename__ = "stunting_regions"
    __table_args__ = (
        CheckConstraint(
            _in_values("level", STUNTING_REGION_LEVELS),
            name="ck_stunting_regions_level",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    level: Mapped[str] = mapped_column(Text, nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("stunting_regions.id", ondelete="RESTRICT")
    )
    # Puskesmas yang melayani kelurahan (hanya untuk level village).
    health_center: Mapped[str | None] = mapped_column(Text)
    # Kode sub unit Perangkat Daerah padanannya (mis. 7.01.0.00.0.00.01.0001), diisi lewat sinkronisasi.
    unit_code: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )

    parent: Mapped[StuntingRegion | None] = relationship(remote_side=[id])
    aliases: Mapped[list[StuntingRegionAlias]] = relationship(
        back_populates="region", cascade="all, delete-orphan"
    )


class StuntingRegionAlias(Base):
    """Nama lain kelurahan di file sumber, disimpan dalam bentuk ternormalisasi."""

    __tablename__ = "stunting_region_aliases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    region_id: Mapped[int] = mapped_column(
        ForeignKey("stunting_regions.id", ondelete="CASCADE"), nullable=False
    )
    alias: Mapped[str] = mapped_column(Text, nullable=False, unique=True)

    region: Mapped[StuntingRegion] = relationship(back_populates="aliases")


class StuntingReport(Base):
    """Satu laporan: jenis sumber × periode × cakupan wilayah."""

    __tablename__ = "stunting_reports"
    __table_args__ = (
        CheckConstraint(
            _in_values("source", STUNTING_SOURCES), name="ck_stunting_reports_source"
        ),
        CheckConstraint(
            _in_values("period_type", STUNTING_PERIOD_TYPES),
            name="ck_stunting_reports_period_type",
        ),
        CheckConstraint(
            "(period_type = 'month' AND period BETWEEN 1 AND 12)"
            " OR (period_type = 'quarter' AND period BETWEEN 1 AND 4)"
            " OR (period_type = 'semester' AND period BETWEEN 1 AND 2)",
            name="ck_stunting_reports_period",
        ),
        Index(
            "uq_stunting_reports_scope",
            "source",
            "year",
            "period",
            text("coalesce(scope_region_id, 0)"),
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    period_type: Mapped[str] = mapped_column(Text, nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    period: Mapped[int] = mapped_column(Integer, nullable=False)
    # Kecamatan untuk data Bangda per kecamatan; NULL = seluruh kota.
    scope_region_id: Mapped[int | None] = mapped_column(
        ForeignKey("stunting_regions.id", ondelete="RESTRICT")
    )
    source_title: Mapped[str | None] = mapped_column(Text)
    data_pulled_at: Mapped[datetime | None] = mapped_column(DateTime)
    row_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )

    scope_region: Mapped[StuntingRegion | None] = relationship()
    values: Mapped[list[StuntingValue]] = relationship(
        back_populates="report", cascade="all, delete-orphan"
    )
    files: Mapped[list[StuntingFile]] = relationship(back_populates="report")


class StuntingValue(Base):
    """Angka mentah per kelurahan per metrik (format panjang, katalog di kode)."""

    __tablename__ = "stunting_values"
    __table_args__ = (
        UniqueConstraint(
            "report_id", "region_id", "metric_code", name="uq_stunting_values_cell"
        ),
        Index("ix_stunting_values_metric", "metric_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[int] = mapped_column(
        ForeignKey("stunting_reports.id", ondelete="CASCADE"), nullable=False
    )
    region_id: Mapped[int] = mapped_column(
        ForeignKey("stunting_regions.id", ondelete="RESTRICT"), nullable=False
    )
    metric_code: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[float] = mapped_column(Numeric(20, 4), nullable=False)

    report: Mapped[StuntingReport] = relationship(back_populates="values")


class StuntingFile(Base):
    """File Excel/PDF/dokumen stunting; isi di disk, DB hanya menyimpan path relatif."""

    __tablename__ = "stunting_files"
    __table_args__ = (
        CheckConstraint(
            _in_values("role", STUNTING_FILE_ROLES), name="ck_stunting_files_role"
        ),
        CheckConstraint(
            _in_values("module", THEMATIC_MODULES), name="ck_stunting_files_module"
        ),
        Index("ix_stunting_files_report", "report_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[int | None] = mapped_column(
        ForeignKey("stunting_reports.id", ondelete="CASCADE")
    )
    role: Mapped[str] = mapped_column(Text, nullable=False)
    # Modul pemilik file (arsip & Data Dukung terpisah per modul).
    module: Mapped[str] = mapped_column(
        Text, nullable=False, default="stunting", server_default=text("'stunting'")
    )
    category: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    year: Mapped[int | None] = mapped_column(Integer)
    original_filename: Mapped[str] = mapped_column(Text, nullable=False)
    stored_path: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    is_public: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    # Versi terbaru untuk laporan & perannya; versi lama tetap disimpan sebagai riwayat.
    is_current: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )
    uploaded_by: Mapped[int | None] = mapped_column(
        ForeignKey("admin_users.id", ondelete="SET NULL")
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )

    report: Mapped[StuntingReport | None] = relationship(back_populates="files")


class StuntingBudgetTagging(Base):
    """Jenis tagging anggaran yang dipakai satu modul tematik untuk satu tahun anggaran."""

    __tablename__ = "stunting_budget_taggings"
    __table_args__ = (
        UniqueConstraint("module", "year", name="uq_stunting_budget_taggings_module_year"),
        CheckConstraint(
            _in_values("module", THEMATIC_MODULES), name="ck_stunting_budget_taggings_module"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    module: Mapped[str] = mapped_column(
        Text, nullable=False, default="stunting", server_default=text("'stunting'")
    )
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    tagging_type_id: Mapped[int] = mapped_column(
        ForeignKey("tagging_types.id", ondelete="CASCADE"), nullable=False
    )
