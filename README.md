# ppm-tools

## Pengujian

Tes otomatis memakai pytest dan database SQLite sementara, sehingga tidak menyentuh `data/ppm_tools.sqlite3`.

```bash
# sekali saja
python -m pip install -r backend/requirements-dev.txt

# jalankan semua tes dari root proyek
python -m pytest
```

Di Windows dengan virtualenv proyek: `.\.venv\Scripts\python.exe -m pytest`.

`tests/test_routes_inventory.py` menjaga daftar URL tetap sama. Jika route memang sengaja diubah, perbarui snapshot:

```bash
python -m pytest tests/test_routes_inventory.py --update-routes
```

## Deploy (Linux + Cloudflare Tunnel)

Gunicorn **harus** mendengar di loopback agar hanya `cloudflared` yang bisa menjangkaunya. Dengan `0.0.0.0`, siapa pun yang menjangkau port server dapat melewati Cloudflare dan memalsukan header IP sehingga pembatasan login/shortlink tidak berlaku.

```bash
cd backend
APBD_ENV=production \
APBD_SECRET_KEY='<acak, panjang, rahasia>' \
APBD_COOKIE_SECURE=1 \
APBD_TRUSTED_PROXY=cloudflare \
APBD_PUBLIC_HOSTS=<domain-publik> \
gunicorn --workers 3 --threads 2 --bind 127.0.0.1:8000 main:app
```

Tiga worker agar impor Excel besar (±20 detik CPU di satu worker) tidak memperlambat pengunjung. Pada uji beban 400 request + impor 12.000 baris, p95 turun dari 2,4–15 detik (2 worker) menjadi ±1 detik (3 worker). Tiap worker memakai ±65–125 MB RAM. Semua state (rate limit, statistik, kunci startup) disimpan di DB/berkas, jadi jumlah worker aman diubah.

Ingress `cloudflared` (`config.yml`) mengarah ke alamat yang sama:

```yaml
ingress:
  - hostname: <domain-publik>
    service: http://127.0.0.1:8000
  - service: http_status:404
```

Urutan saat pertama kali menerapkan:
1. Ubah bind ke `127.0.0.1`, restart, pastikan situs tetap terbuka lewat domain Cloudflare.
2. Dari komputer lain di jaringan, `curl http://<ip-server>:8000/` harus gagal tersambung.
3. Baru set `APBD_TRUSTED_PROXY=cloudflare` dan restart.

Sebelum setiap deploy, backup database (migrasi berjalan saat aplikasi start). Database memakai mode WAL, jadi jangan menyalin file `.sqlite3` mentah saat aplikasi berjalan (berkas `-wal`/`-shm` ikut berisi data). Pakai perintah berikut, aman dijalankan saat aplikasi hidup:

```bash
python3 -c "import sqlite3; s=sqlite3.connect('data/ppm_tools.sqlite3'); d=sqlite3.connect('backup-$(date +%F).sqlite3'); s.backup(d)"
```

### Deploy fitur Indikator Pembangunan (dev1)

Tidak ada variabel lingkungan atau dependensi baru. Langkahnya:
1. Backup database dengan perintah di atas.
2. Deploy kode, lalu restart Gunicorn. Lima tabel baru (`indicator_tagging_types`, `development_indicators`, `indicator_taggings`, `indicator_targets`, `indicator_achievements`) dibuat otomatis saat start; data lama tidak diubah.
3. Isi data lewat **Admin → Indikator Pembangunan**: buat dokumen (RPJMD dulu, lalu RKPD dengan acuan RPJMD), tambah indikator, isi target dan capaian di tabel atau lewat **Impor Excel** (unduh template → Periksa → Terapkan).
4. Cek `/indikator` dan panel Ringkasan Indikator di Dashboard. Renja tampil otomatis bila data Realisasi memuat target kinerja tingkat Program.

Halaman baru: `/rincian-program` (tabel rincian anggaran yang dulu ada di Dashboard), `/indikator`, dan `/admin/indikator-pembangunan`. Versi aset (`?v=`) sudah dinaikkan, jadi browser pengunjung otomatis memuat CSS/JS baru.

### Deploy fitur Data Stunting

1. Backup database (perintah di atas). Tidak ada dependensi baru.
2. Deploy kode dan restart Gunicorn. Enam tabel `stunting_*` dibuat otomatis; master 4 kecamatan dan 27 kelurahan beserta puskesmasnya diisi sekali saat tabel masih kosong.
3. Pastikan user layanan bisa menulis folder file stunting (bawaan `data/stunting_files/`, atau set `APBD_STUNTING_FILE_DIR`). **Folder ini wajib ikut dibackup** bersama database: DB hanya menyimpan path file Excel/PDF/dokumen.
4. Bila memakai Nginx di depan Gunicorn, naikkan `client_max_body_size` ke minimal 21m agar PDF resmi 20 MB bisa diunggah.
5. Daftar wilayah (4 kecamatan, 27 kelurahan, puskesmas) bisa dilihat di **Admin → Data Tematik → Wilayah** (baca saja). Nama kelurahan yang ditulis berbeda di file dikenali lewat alias dari hasil Periksa.
6. Isi data lewat **Admin → Data Tematik → Stunting**: unggah Excel bulanan (`.xlsx`; file `.xls` dari Dinkes disimpan ulang sebagai `.xlsx`), lalu PDF bertanda tangan bulan yang sama. Data semesteran Bangda bisa diunggah per kecamatan (Excel atau halaman tersimpan `.mhtml`).
7. Untuk halaman Anggaran, tandai sub kegiatan dengan jenis tagging yang namanya memuat "stunting" (atau pilih jenis tagging di Admin → Tematik → Stunting → Pengaturan anggaran). Rekap tahunan dari survei dapat diisi sebagai dokumen tematik "Stunting" di Indikator Pembangunan.

Halaman baru: `/kemiskinan`, `/kemiskinan/statistik`, `/kemiskinan/anggaran`, `/kemiskinan/data-dukung` (`/poverty` dialihkan ke sini), `/stunting`, `/stunting/statistik`, `/stunting/anggaran`, `/stunting/data-dukung`, dan `/admin/stunting`.

### Deploy data tematik multi-modul (skema v8)

1. Backup database **dan** folder file stunting (perintah di atas). Tidak ada dependensi baru.
2. Deploy kode dan restart Gunicorn. Migrasi v8 berjalan sekali saat start (log: `Skema database diperbarui dari versi 7 ke 9.` bila langsung dari v7): tabel `stunting_reports` dan `stunting_budget_taggings` disalin ulang (menerima periode triwulan dan sumber kemiskinan, pengaturan anggaran per modul), `stunting_files` mendapat kolom `module`. Data lama tetap dan otomatis tercatat sebagai modul Stunting.
3. Migrasi v9 (polaritas indikator `netral`) ikut berjalan pada start yang sama dan menyalin ulang tabel `development_indicators`; backup tetap wajib.
4. Admin: **Tematik → Stunting** (`/admin/tematik/stunting`, URL lama `/admin/stunting` tetap jalan) dan **Tematik → Kemiskinan** (`/admin/tematik/kemiskinan`). Anggaran kemiskinan otomatis memakai jenis tagging yang namanya memuat "miskin", atau pilih di Pengaturan anggaran modul Kemiskinan.
5. Modul Kemiskinan: buka **Admin → Data Tematik → Kemiskinan → Kelengkapan data**, klik **Siapkan indikator kemiskinan** (membuat 8 indikator KMS-01..08), lalu isi capaian tahunan BPS di **Indikator Pembangunan**.
6. Rekap DTSEN triwulanan: **Admin → Tematik → Kemiskinan → Unggah data**, pilih Excel rekap per kelurahan (file Excel bernama `.xls` yang isinya format `.xlsx` juga diterima), pastikan tahun dan triwulan, **Periksa** lalu **Terapkan**. Jumlah desil 1–10 + belum pemeringkatan harus sama dengan jumlah keluarga/individu, dan baris TOTAL harus cocok. File berisi data perorangan (NIK/Nama/Alamat) ditolak. Tidak ada migrasi database.

Catatan P-H: endpoint `POST /api/admin/stunting/regions/sync` sudah dihapus (wilayah kini hanya-baca di admin; ubah lewat nama/alias bila perlu). Tidak ada migrasi atau dependensi baru.

### Deploy perbaikan tampilan dev2

Tidak ada migrasi, variabel lingkungan, atau dependensi baru; cukup deploy kode dan restart Gunicorn (versi aset otomatis).
- Halaman **Anggaran** stunting dan kemiskinan kini tanpa pilihan tahun/tahapan: tampil otomatis dari tahapan bernama persis **"Penetapan APBD"** pada tahun terbesar yang punya sub kegiatan bertanda. Periksa nama tahapan di Admin → Pengaturan → Tahapan dan Jenis Tagging bila halaman menampilkan "belum ada tahapan Penetapan APBD".
- Rangkuman halaman **Tagging** berubah (Perangkat Daerah, Program, Sub Kegiatan, Porsi dari total APBD).
- Admin: menu **Tematik** tunggal dengan tab bagian; grup menu Anggaran dan Pengaturan terlipat.
- Dashboard: kartu **Data Kemiskinan** di bawah kartu Data Stunting.

### Deploy impor laporan e-Monev (skema v10)

1. Backup database (perintah di atas). Tidak ada dependensi baru (memakai `lxml` yang sudah ada).
2. Deploy kode dan restart Gunicorn. Migrasi v10 menambah kolom `target_period`, `reported_budget`, `note`, `evidence_url` ke `performance_results`; tabel `strategic_indicators`, `strategic_results`, dan `performance_reports` dibuat otomatis. Data lama tidak berubah.
3. Admin → Realisasi Anggaran dan Kinerja: pilih tahun, periode (harus sama dengan triwulan di judul laporan), lalu unggah file `.xls` hasil cetak e-Monev (satu file per perangkat daerah). Tabel data menampilkan Target Triwulan, Keterangan, dan Bukti; bagian "Tujuan, Sasaran, dan ringkasan laporan" menampilkan sisanya.
4. Catatan: Ket pada laporan dibaca sebagai teks (selain "-") dan tautan bukti; label baris Ket tidak ada di file, jadi teks digabung apa adanya.

### Variabel lingkungan

| Variabel | Fungsi | Default |
|---|---|---|
| `APBD_ENV` | `production` mewajibkan `APBD_SECRET_KEY` | `development` |
| `APBD_SECRET_KEY` | Kunci sesi, token form, dan hash rate limit | acak per start (dev) |
| `APBD_DATABASE` | Lokasi file SQLite | `data/ppm_tools.sqlite3` |
| `APBD_COOKIE_SECURE` | Cookie sesi hanya via HTTPS | mati |
| `APBD_ADMIN_USERNAME` / `APBD_ADMIN_PASSWORD` | Membuat admin awal bila belum ada | — |
| `APBD_ADMIN_IDLE_MINUTES` | Admin keluar otomatis setelah sekian menit tanpa aktivitas (peringatan 60 detik sebelumnya) | `60` |
| `APBD_ADMIN_SESSION_HOURS` | Umur maksimum sesi admin sejak login walau aktif; set `1` untuk batas mutlak 1 jam | `12` |
| `APBD_TRUSTED_PROXY` | `cloudflare`: baca IP pengunjung dari `CF-Connecting-IP` (hanya untuk koneksi dari loopback) | kosong |
| `APBD_PUBLIC_HOSTS` | Domain situs (pisahkan koma); shortlink tidak boleh mengarah ke sini | kosong (host request tetap diperiksa) |
| `APBD_LOGIN_LIMIT_IP` / `APBD_LOGIN_LIMIT_USERNAME` | Batas login gagal per 15 menit | `5` / `20` |
| `APBD_SHORTLINK_LIMIT_HOUR` / `_DAY` | Batas shortlink publik per IP | `5` / `20` |
| `APBD_SHORTLINK_LIMIT_GLOBAL_DAY` | Batas shortlink publik semua pengunjung per hari | `100` |
| `APBD_MAX_UPLOAD_MB` | Batas keras body request (file Excel tetap maks. 5 MB) | `6` |
| `APBD_CSP_ENFORCE` | `1`: tegakkan CSP (default hanya Report-Only) | mati |
| `APBD_SQLITE_WAL` | `0`: kembali ke journal mode `DELETE` (default WAL; butuh izin tulis folder `data/` dan disk lokal, bukan NFS/SMB) | `1` |
| `APBD_PERFORMANCE_LOGGING` | Log durasi & jumlah query endpoint publik utama | mati |
| `APBD_STUNTING_FILE_DIR` | Folder penyimpanan file stunting (Excel sumber, PDF resmi, dokumen); ikut dibackup | `data/stunting_files` |
| `APBD_STUNTING_MAX_PDF_MB` | Batas ukuran PDF resmi stunting (file lain tetap 5 MB) | `20` |
| `APBD_STUNTING_SHOW_DRAFT` | `0`: sembunyikan data bulanan/semesteran yang belum punya PDF resmi dari halaman publik | `1` |

## Pembaruan skema v11 (hierarki, realisasi e-Rekap, sub tagging)
1. **Cadangkan database dulu** (salin file `.sqlite3` utama sebelum deploy).
2. Deploy dan restart. Migrasi v11 berjalan sekali: kolom induk (urusan, bidang, program, kegiatan), kolom `realization`/`remark` pada rincian anggaran, tabel sub tagging; induk diisi otomatis dari kode.
3. Impor file e-Rekap (kolom KODE/NAMA SKPD, UNIT SKPD, GIAT, SUB GIAT, TOTAL ANGGARAN, TOTAL REALISASI) didukung. File ini tidak memuat paket/sumber dana: mengimpornya ke tahapan yang sudah punya baris paket **mengganti** paket tersebut (respons impor memberi peringatan).
4. Sub tagging dikelola di Admin → Tahapan dan Jenis Tagging; template Excel tagging diunduh dari halaman Tagging Sub Kegiatan.
