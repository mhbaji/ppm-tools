"""Level pekerjaan e-Monev/RENJA bersifat tetap, jadi diisi otomatis (tanpa halaman admin)."""

from sqlalchemy import select

from .models import JobLevel

JOB_LEVELS = ("Urusan", "Bidang Urusan", "Program", "Kegiatan", "Sub Kegiatan", "Paket/Kelompok")


def _key(name: str) -> str:
    return " ".join(name.casefold().replace("_", " ").split())


def seed_job_levels(connection) -> None:
    """Tambahkan level yang belum ada; nama lama (huruf/garis bawah berbeda) dibiarkan."""
    existing = {_key(name) for name in connection.scalars(select(JobLevel.name))}
    for name in JOB_LEVELS:
        if _key(name) not in existing:
            connection.execute(JobLevel.__table__.insert().prefix_with("OR IGNORE"), {"name": name})
