# Pekerjaan Tampilan

## Struktur halaman
- Semua dokumen HTML disimpan di `frontend/pages/`; aset CSS dan JavaScript tetap di `frontend/css/` dan `frontend/js/`.
- Nama berkas halaman dan skrip menggunakan bahasa Inggris. URL publik/admin yang sudah dipakai klien tetap dipertahankan untuk kompatibilitas.
- Layout menyesuaikan layar kecil mulai lebar 320 px; tabel panjang menggunakan area gulir horizontal.
- `frontend/js/common.js` memuat helper bersama di `window.PPM`: `fetchJson` (header Accept/JSON, CSRF untuk non-GET, opsi arahkan ke `/login` saat 401, error membawa `.status`) dan `enhanceMultiSelect` (pemilih berkotak centang; lihat di bawah). Setiap halaman yang skripnya memakai `window.PPM` memuat `common.js?v=N` **sebelum** skrip halaman; tes `test_frontend_common.py` menjaga urutan ini.

- **Pemilih multi** (`PPM.enhanceMultiSelect`): `<select multiple data-multi-picker="subunit" aria-labelledby="…">` otomatis diganti tombol ringkas + panel (cari, Pilih semua/Kosongkan, penghitung) + chip terpilih. `<select>` asli tetap jadi sumber nilai (disembunyikan): skrip halaman mengisi opsi dan membaca `selectedOptions` seperti biasa; pilihan pengguna memicu event `change`. Dipakai di Rincian Program, Tagging, dan Realisasi.

## Navigasi, warna, dan versi aset (tahap P-A)
- **Menu terpusat.** Halaman tidak lagi menulis menu sendiri. Penanda `<!-- partial:public-header -->`, `<!-- partial:stunting-nav -->`, dan `<!-- partial:admin-sidebar -->` diganti server dengan HTML dari `backend/app/navigation.py` (`PUBLIC_MENU`, `ADMIN_MENU`, `STUNTING_MENU`). Halaman aktif ditandai `aria-current="page"` berdasarkan path (termasuk path alias lewat `also`, mis. `/shortlink` → Tautan, `/admin/tagging-types` → Tahapan dan Jenis Tagging). Menu baru cukup ditambah di `navigation.py`; `tests/test_navigation.py` memastikan setiap halaman memakai penanda dan tepat satu tautan aktif.
- **Menu publik**: Beranda · Anggaran ▾ (Rincian Program, Tagging, Perbandingan Anggaran) · Kinerja ▾ (Realisasi dan Capaian, Indikator Pembangunan) · Tematik ▾ (Stunting) · Tautan · Admin. Dropdown dibuka dengan klik/Enter, ditutup dengan Esc atau klik di luar (`js/nav.js`, disisipkan otomatis ke `<head>` halaman yang memakai penanda). Tanpa JavaScript grup tetap terbuka saat hover/fokus. Di ≤ 900 px menu dilipat ke tombol **Menu** dan grup tampil sebagai daftar berjudul.
- **Sub-situs** (Stunting) memakai header utama yang sama ditambah bar sub-situs (`.subsite-bar`) berisi Dashboard · Statistik · Anggaran · Data Dukung.
- **Menu admin** (grup dengan lebih dari 2 tautan, saat ini Anggaran dan Pengaturan, terlipat memakai `<details>` dan terbuka otomatis bila berisi halaman aktif; batas `COLLAPSE_AFTER` di `navigation.py`) dikelompokkan: Ringkasan (Dashboard, Statistik Pengunjung) · Anggaran (Sub Kegiatan, Tagging Sub Kegiatan, Realisasi Anggaran dan Kinerja) · Perencanaan (Indikator Pembangunan) · Data Tematik (satu tautan **Tematik** → `/admin/tematik`; Stunting/Kemiskinan dipilih lewat dropdown di dalam halaman) · Pengaturan (Tahapan dan Jenis Tagging, Perangkat Daerah, Satuan, Tautan dan Pendekin). "Statistik Web dan API" berganti nama jadi "Statistik Pengunjung". Halaman "Level Pekerjaan" dihapus (level bersifat tetap dan diisi otomatis, `app/job_levels.py`) dan daftar indikator kinerja tidak lagi dikelola manual (dibuat oleh impor realisasi); yang tersisa halaman **Satuan**.
- **Token warna.** Semua warna CSS adalah variabel di `frontend/css/tokens.css` (dimuat paling awal di setiap halaman). Nama semantik (`--ink`, `--muted`, `--line`, `--surface`, `--blue`, `--blue-dark`, `--soft-blue`, `--shadow-menu`) lalu token palet `--<peran>-<keluarga>-<kecerahan>`: peran `fg` (teks/ikon), `bg` (latar), `line` (garis/bayangan). Jangan menulis kode warna langsung di `apbd.css`/`admin.css`/`stunting.css`; tambahkan token. Nilai token pada tahap ini sama persis dengan warna lama (dibandingkan piksel per halaman di 1280 dan 375 px).
- **Versi aset otomatis.** Tulis `<link href="/css/x.css">` / `<script src="/js/x.js">` tanpa `?v=`; server menambah `?v=<10 karakter hash isi file>` saat menyajikan halaman (dibaca ulang hanya bila file berubah). Aset ber-`v` di-cache setahun (`immutable`); halaman HTML dikirim `Cache-Control: no-cache` + ETag (304 bila tidak berubah). Angka `?v=N` di catatan lama di bawah ini tidak berlaku lagi.

## Palet, mode gelap, dan kolom tabel (tahap P-B)
- **Palet**: token semantik di awal `tokens.css` (`--ink`, `--muted`, `--line`, `--surface`, `--page-bg`, `--soft-blue`, `--blue`/`--blue-dark` untuk isian tombol dan garis, `--accent`/`--accent-strong` untuk teks tautan, `--shadow-rgb`/`--backdrop-rgb`/`--focus-rgb` untuk bayangan `rgb(var(--shadow-rgb) / 8%)`, `--chart-*` untuk grafik). Biru utama disegarkan, teks samar digelapkan agar lolos kontras AA, logo bergradien.
- **Mode gelap**: blok `:root[data-theme="dark"]` di akhir `tokens.css` **dibuat oleh** `python tools/theme_gen.py` dari token terang (aturan per peran: latar terang → latar gelap berona sama, teks gelap → teks terang, garis diredupkan, isian tombol tetap). Nilai semantik gelap diatur tangan di `DARK_SEMANTIC` dalam skrip. Setelah menambah/mengubah token terang, jalankan skrip itu; `tests/test_navigation.py` memastikan setiap token terang punya pasangan gelap dan CSS halaman tidak memuat kode warna langsung.
- `js/theme.js` disisipkan server **sebelum** stylesheet (tanpa `defer`) sehingga tidak berkedip: bawaan mengikuti sistem (`prefers-color-scheme`), tombol ☾/☀ (`[data-theme-toggle]`, di menu publik dan sidebar admin) menyimpan pilihan di `localStorage` (`ppm-theme`). Cetak/PDF selalu terang (`beforeprint`/`afterprint`). Grafik SVG mengambil warna lewat `style` + `var(--chart-*)` sehingga ikut tema.
- Kontras diperiksa otomatis di 22 halaman publik/admin, terang dan gelap: tidak ada teks di bawah WCAG AA (4,5:1; 3:1 untuk teks besar).
- **Kelas kolom tabel** (dipasang pada `<th>`/`<td>`/`<col>`, penerapan per halaman di tahap P-G): `col-no` (nomor, rata kanan), `col-code` (kode, monospace, tidak membungkus), `col-name` (nama/uraian, min. 16rem, mengambil sisa ruang), `col-num` (angka, rata kanan, angka tabular), `col-status`, `col-action`; `table-fit` untuk tabel kecil yang tidak perlu selebar layar. `.numeric-cell` yang sudah ada juga memakai angka tabular.

## Publik / Dashboard (`/`, `index.html` + `apbd.js`)
- [x] Menampilkan Ringkasan Umum dan Ringkasan Tagging per tahun dan tahapan, dengan tahun saat ini dipilih jika tersedia.
- [x] Tabel rincian anggaran dipindah ke halaman Rincian Program (dev1, keputusan D1).

- [x] Panel **Ringkasan Indikator** (di bawah Ringkasan Tagging, mengikuti tahun saja): satu baris per dokumen yang berlaku pada tahun itu + Renja gabungan; jumlah indikator, baik, perlu perhatian, belum dinilai, bilah sebaran status (warna + label aksesibel) dan % baik dari yang dinilai. Nama dokumen menaut ke `/indikator?tagging=…&tahun=…`; tahun tanpa data menampilkan keadaan kosong. `apbd.js?v=32`, `apbd.css?v=37`.

## Publik / Rincian Program (`/rincian-program`, `budget-details.html` + `budget-details.js`)
- [x] Tabel hierarki SKPD → Program → Kegiatan → Sub Kegiatan → Paket/Kelompok dengan buka/tutup, filter tingkat tampilan, pencarian per tingkat, dan pagination.
- [x] Toolbar dikelompokkan **Cari** (tingkat → nama/kode pada tingkat itu → Cari/Hapus; kata kunci tambahan opsional untuk semua kolom hanya di bawah tingkat SKPD), **Tampilan** (tampilkan hingga, buka semua rincian), dan **Unduh** (subunit, Excel, PDF). Kotak utama selalu dikirim sebagai `level_q`, kata kunci tambahan sebagai `q`; mengganti tingkat hanya mengubah label, pencarian diterapkan saat Cari ditekan.
- [x] Pemilih multi-subunit khusus unduhan; tanpa pilihan, semua subunit diekspor (Excel server, PDF cetak browser).
- [x] Rincian Program, Perbandingan Anggaran, dan Tagging dapat ditampilkan hingga Rekening Belanja (kode dan nama rekening).

## Publik / Realisasi dan Capaian
- [x] Menyediakan filter tahun, periode, dan beberapa subunit.
- [x] Memperjelas pemilihan beberapa subunit dan menata kartu ringkasan.
- [x] Menyediakan pencarian, sorting, pagination, ringkasan, serta ekspor Excel/PDF.
- [x] Menampilkan capaian hanya pada level Program dan Sub Unit.
- [x] Periode otomatis memilih periode terbaru yang sudah berisi data pada tahun terpilih; admin `/admin/realisasi` juga, untuk tampilan data (form unggah tetap manual).

## Publik / Indikator Pembangunan (`/indikator`, `public-indicators.html` + `public-indicators.js`)
- [x] Pilih dokumen (kelompok: Dokumen perencanaan, Tematik, Renja) dan tahun; bawaan RPJMD yang mencakup tahun berjalan. Renja meminta perangkat daerah/sub unit dan tidak punya mode series.
- [x] Mode tahun: indikator per kelompok dengan target (tanda bila mengacu dokumen lain), capaian, % capaian, dan status berwarna + teks (skala Permendagri 86/2017). Mode "Semua tahun (series)": baseline, target/capaian tiap tahun, sparkline tren, status terakhir.
- [x] Kartu ringkasan: jumlah, baik (≥ 76%), perlu perhatian, belum dapat dinilai.
- [x] Pencarian, dialog detail (grafik SVG target vs capaian per dokumen + tabel), ekspor Excel dan PDF (jendela cetak). Status filter disimpan di URL (`?tagging=&tahun=&unit=&q=`).
- [x] Masuk menu publik grup **Kinerja → Indikator Pembangunan**.

## Publik / Tautan
- [x] `/tautan` dan `/shortlink` menyajikan halaman gabungan **Tautan dan Pendekin** dengan dropdown mode; URL lama memilih mode awal yang sesuai.
- [x] Mode Shortlink tetap menggunakan token, waktu minimum, honeypot, dan proteksi pembuatan publik yang sama.
- [x] Menampilkan topik utama, hingga lima topik rincian terbaru, serta tautan aktif.
- [x] Menampilkan deskripsi, gambar, tag, dan tanggal publikasi.
- [x] Menyediakan pencarian seluruh topik dan tautan aktif, dengan hasil yang menunjukkan hierarki topiknya.
- [x] Menampilkan ringkasan topik utama, kartu subtopik, dan kartu tautan.
- [x] Menampilkan tanggal publikasi di atas judul kartu tautan.
- [x] Mendukung alias kustom topik pada URL `/t/<alias>`; URL alias lama `/tautan/<alias>` tetap berfungsi.
- [x] Memakai nama topik utama/rincian sebagai judul, menampilkan breadcrumb klikabel `Tautan / Topik Utama / Topik Rincian`, serta membatasi ringkasan ke halaman awal semua topik utama.

## Admin / Tautan
- [x] `/admin/tautan` dan `/admin/shortlinks` menyajikan halaman gabungan **Tautan dan Pendekin** dengan sidebar admin yang sama.
- [x] Menyediakan dropdown untuk berpindah antara panel Tautan dan Shortlink tanpa menghilangkan sidebar.
- [x] Form topik mewajibkan alias custom sebelum deskripsi; tidak ada pilihan tindak lanjut setelah topik disimpan. Shortlink tetap mandiri pada panelnya.
- [x] Mengelola topik utama dan topik rincian.
- [x] Mengelola tautan dengan status aktif/nonaktif dan batas hak edit/hapus berdasarkan pembuat.
- [x] Menyediakan pencarian daftar topik dan tautan.
- [x] Menata form topik dan tautan berdampingan pada layar lebar serta bertumpuk pada layar sempit.

## Publik / Navigasi dan Perbandingan Anggaran
- [x] Menyamakan susunan navigasi publik serta menandai halaman aktif dengan gaya konsisten.
- [x] Membatasi rincian Dashboard sampai Paket/Kelompok (Perbandingan Anggaran dapat hingga Rekening Belanja).
- [x] Menerapkan pilihan tahun/sumber Perbandingan Anggaran hanya setelah tombol Tampilkan ditekan.
- [x] Menghapus opsi semua tahun dari pilihan sumber Perbandingan Anggaran.

## Admin / Sub Kegiatan
- [x] Menyediakan form unggah Excel dan pilihan tahun.
- [x] Menampilkan pilihan tahun dan tahapan; tahun saat ini dipilih bila tersedia, selain itu placeholder `Pilih Tahun`.
- [x] Menampilkan ringkasan jumlah SKPD, program, kegiatan, dan sub kegiatan.
- [x] Menampilkan tabel kode, hierarki, pagu, dan sumber dana.
- [x] Mendukung buka/tutup rincian sampai tingkat rekening.
- [x] Impor selalu membuat tahapan baru; data tahapan lama tidak diganti.

## Admin / Jenis Tagging
- [x] Menyediakan form tambah dengan kode otomatis dan pilihan tahun.
- [x] Menolak nama jenis tagging duplikat pada tahun yang sama.
- [x] Menampilkan kode, nama, tahun, serta aksi edit dan hapus.

## Admin / Indikator Pembangunan (`/admin/indikator-pembangunan`, `development-indicators.html` + `development-indicators.js`)

- Satu halaman, empat bagian lewat select "Pilih bagian" (diingat di hash URL `#values`, `#indicators`, `#types`, `#import`). Bila belum ada dokumen, halaman langsung membuka bagian Jenis tagging.
- **Jenis tagging (dokumen):** form kategori/kode/nama/tahun/PD/acuan/keterangan + tabel dengan jumlah indikator. RKPD: tahun akhir terkunci sama dengan tahun awal, dan acuan otomatis dipilih ke RPJMD yang mencakup tahunnya. Renstra: PD wajib. Renja tidak ada di pilihan.
- **Indikator:** filter cari/dokumen/tingkat/PD, 50 per halaman. Form tambah/edit muncul di atas daftar: kode, nama, satuan (katalog satuan), tingkat (program → pilihan program tampil), polaritas, PD, sumber data, definisi, dan daftar dokumen bercentang dengan kelompok + urutan. Melepas centang dokumen saat edit meminta konfirmasi karena target dokumen itu ikut terhapus.
- **Target dan capaian:** pilih dokumen → baris = indikator (urut `sort_order`, lalu kode), kolom = baseline (capaian tahun sebelum dokumen) + tiap tahun dokumen (kotak atas target, bawah capaian), simpan per baris. Target kosong menampilkan nilai dokumen acuan secara samar (placeholder). Capaian satu angka per tahun untuk semua dokumen. Isian angka memakai koma desimal tanpa pemisah ribuan; isian berhuruf disimpan sebagai teks (miring); isian yang hanya angka/titik/koma tapi tidak sah (mis. `1.234,5`) ditandai merah dan tidak dikirim. Tabel digulir ke samping dengan kolom indikator tetap (sticky).
- **Impor Excel:** pilih dokumen → unduh template kosong/terisi → unggah → **Periksa** (dry-run, menampilkan ringkasan atau daftar galat per baris) → **Terapkan** (aktif hanya setelah pemeriksaan lolos untuk file yang sama; mengganti file mengunci lagi). Setelah diterapkan, daftar indikator, dokumen, dan tabel nilai dimuat ulang; riwayat 10 unggahan terakhir bisa diunduh.
- Menu "Indikator Pembangunan" ada di grup Perencanaan sidebar admin.

## Admin / Tagging Sub Kegiatan

- [x] Panel **Tagging dari daftar aturan**: unduh template, Periksa (termasuk pilihan baris yang kode/namanya tidak cocok penuh), Terapkan (`js/tagging-rules.js`).

- [x] Panel **Tagging manual**: pilih tahun, tahapan, jenis tagging, dan sub unit (kosong = semua sub unit, berhalaman); centang sub kegiatan, paket/kelompok, atau rekening belanja (tingkat atas mencakup di bawahnya), pilih sub tagging, simpan per sub kegiatan atau sekaligus (`js/tagging-manual.js`).
- [x] Menyediakan unggah Excel, pilihan tahun, dan jenis tagging.
- [x] Menampilkan pilihan semua jenis tagging dan menyaring daftar berdasarkan pilihan.
- [x] Menyediakan pencarian kode/nama dan pagination 10, 25, 50, atau 100 baris (default 10).
- [x] Menyusun filter dalam satu baris pada layar lebar.
- [x] Menampilkan ringkasan jumlah sub kegiatan.

# Pekerjaan API

## Catatan kebutuhan API
- Dashboard menggunakan `GET /api/years`, `GET /api/tahapan`, dan `GET /api/tagging-summary`. Ringkasan mengembalikan total sub kegiatan, total yang belum ditagging, dan per jenis tagging: jumlah OPD, sub kegiatan, dan pagu.
- Sub Kegiatan menggunakan `GET /api/anggaran` untuk data hierarki, `GET /api/admin/sub-kegiatan/summary` untuk jumlah SKPD/program/kegiatan/sub kegiatan, dan `POST /api/admin/sub-kegiatan/import` untuk impor Excel ke tahapan baru. Workbook berisi kolom referensi APBD dan `PAGU`; nilai tahun dari form diterapkan ke impor.
- Jenis Tagging menggunakan `GET/POST /api/admin/tagging-types`, `PATCH /api/admin/tagging-types/<code>`, dan `DELETE /api/admin/tagging-types/<code>`. Nama duplikat pada tahun yang sama ditolak.
- Tagging Sub Kegiatan menggunakan `GET/PUT /api/admin/tagging-sub-kegiatan` dan `POST /api/admin/tagging-sub-kegiatan/import`. File impor tagging harus memiliki kolom `KODE SUB KEGIATAN`; penandaan lain tidak dihapus.
- Semua mutasi admin memerlukan autentikasi dan token CSRF. API tagging lama tetap dipertahankan sebagai alias.
- Blueprint `pages`, `public`, dan `admin` dipisahkan sesuai tujuan; helper dan handler error bersama berada di modul routes.

## Status API
- [x] Mencatat kontrak API tiap tampilan admin.
- [x] Menyediakan API modular untuk dashboard, sub kegiatan, jenis tagging, dan tagging sub kegiatan.
- [x] Memvalidasi workbook, tahun, tahapan, serta referensi sebelum menyimpan impor.
- [x] Mencegah penggantian data APBD lama saat impor; tiap impor menambahkan tahapan baru.

# Pekerjaan JavaScript
- [x] Mengintegrasikan API dashboard dan menampilkan ringkasan rinci.
- [x] Mengintegrasikan API Sub Kegiatan, impor file, ringkasan, dan hierarki yang dapat dibuka/tutup.
- [x] Mengintegrasikan API CRUD Jenis Tagging.
- [x] Mengintegrasikan API pencarian, filter, pagination, simpan, dan impor Tagging Sub Kegiatan.

# Catatan Implementasi
- Ekspor workbook Excel Rincian Program dibuat server melalui `/api/anggaran`; ekspor Tagging dan Perbandingan Anggaran dibuat di browser, sedangkan Realisasi memakai ekspor server terfilter. PDF menggunakan alur cetak browser.
- File impor Sub Kegiatan dan Tagging Sub Kegiatan disimpan di `data/admin_uploads`; tabel `admin_upload` hanya menyimpan metadata dan URL. `GET /api/admin/uploads` mendukung pencarian serta pagination 10/25/50/100, URL file memerlukan autentikasi admin, dan `DELETE /api/admin/uploads/<id>` menghapus metadata beserta file storage.
- Fitur Dinamisasi Anggaran sudah dihapus (halaman, JS, CSS `.dynamic-*`, dan handler backend). Ringkasan fitur dan cara mengambil kode lamanya ada di `.style/arsip-dinamisasi-anggaran.md` (acuan commit `455f288`).
- Perbandingan Anggaran memulai dua sumber. Pemilihan sumber Tagging menampilkan pilihan Tahapan dan mengirim pilihan tersebut ke API.
- Dashboard Admin menampilkan realisasi anggaran dan persentase realisasi; metrik sub kegiatan belum ditagging tidak lagi ditampilkan.
- Tabel Perangkat Daerah menggunakan lebar konten dan overflow horizontal pada viewport sempit.
- Database default berada di `data/ppm_tools.sqlite3`. Saat pertama kali berpindah dari database lama, aplikasi menyalin datanya dan mempertahankan database asal sebagai cadangan; nama tabel dan kolom disimpan dalam bahasa Inggris.

## Admin / Statistik Web dan API
- [x] Menampilkan dua grafik terpisah untuk request halaman publik dan API publik.
- [x] Menyediakan rentang 365, 30, dan 7 hari serta 24 jam dan 60 menit, dengan bucket UTC yang mencakup bucket terkini.
- [x] Menampilkan total request dan 10 route teratas; halaman admin dan aset statis tidak dihitung sebagai halaman publik.
- [x] Menyediakan status loading, error, dan data kosong serta melindungi API statistik dengan autentikasi admin.
- [x] Menyimpan agregat request per menit/jam/hari dan membersihkan bucket lama; metrik adalah jumlah request, bukan pengunjung unik.

## Publik / Shortlink
- [x] Menyediakan form pembuatan tanpa login dengan URL tujuan, alias custom, judul, token bertanda tangan, waktu minimum, honeypot, dan batas per sesi.
- [x] Membatasi URL tujuan pada HTTP/HTTPS, alias pada 3–63 karakter huruf kecil/angka/tanda hubung/garis bawah, serta menolak alias duplikat.
- [x] Mengalihkan alias aktif melalui `/s/<alias>`, menolak alias nonaktif/tidak ditemukan, dan mengembalikan status kedaluwarsa secara eksplisit.
- [x] Mencatat klik sebagai agregat per shortlink per tahun; setiap redirect valid dihitung termasuk kunjungan ulang/bot.
- [x] Mengintegrasikan tautan Shortlink pada navigasi publik.

## Admin / Shortlink
- [x] Menampilkan jumlah total, aktif/nonaktif, serta jumlah dibuat/diklik dalam satu kartu untuk tiap kelompok tahun hingga sebelum N-2.
- [x] Menyediakan form pembuatan shortlink admin di bawah ringkasan dan sebelum daftar, dengan validasi dan tautan hasil.
- [x] Menyediakan pencarian URL panjang/alias/judul, pagination, jumlah klik, waktu dibuat/diupdate, dan aksi edit/hapus/aktif/nonaktif.
- [x] Memungkinkan admin mengubah alias, judul, URL tujuan, dan masa berlaku; mutasi dilindungi autentikasi dan CSRF.
- [x] Mengintegrasikan tautan ke navigasi admin serta mempertahankan tampilan tabel yang dapat digulir pada viewport sempit.
- [x] Mempertahankan API, autentikasi/CSRF, dan pengelolaan Shortlink pada halaman admin gabungan.

## Keamanan dan batas unggah
- [x] Form unggah Sub Kegiatan, Tagging Sub Kegiatan, dan Realisasi menampilkan batas "maks. 5 MB" dan menolak file lebih besar di browser sebelum dikirim; server tetap memvalidasi ulang.
- [x] `subactivity-tagging.html` memuat `/js/subactivity-tagging.js` (sebelumnya merujuk berkas `tagging-subactivities.js` yang tidak ada sehingga halaman tidak berfungsi).
- [x] Halaman tidak memakai `<script>` inline, atribut `style=""`, atau handler `on*=""`, agar CSP ketat dapat ditegakkan. Tes `tests/test_security_headers.py` menjaga aturan ini dan memastikan semua aset JS/CSS yang dirujuk halaman tersedia.
- [x] Panel Shortlink admin menyediakan filter **Sumber** (Semua/Publik/Admin), label "Dibuat publik/admin" di setiap baris, dan kartu ringkasan jumlah shortlink publik 24 jam dan 7 hari terakhir.
- [x] Form login dan form Shortlink publik menampilkan pesan dari server saat batas percobaan/pembuatan tercapai (`429`).

## Publik / Kemiskinan (`/kemiskinan/*`)
- [x] Header sendiri ("Kemiskinan Kota Tegal") dengan navigasi Dashboard · Statistik · Anggaran · Data Dukung (partial `poverty-nav`), menu publik Tematik → Kemiskinan. `<body data-module="poverty">` membuat `stunting-common.js`, `stunting-budget.js`, `stunting-files.js` memakai API `/api/kemiskinan/*`.
- [x] Dashboard (`poverty-dashboard.js`): kartu 8 indikator (utama KMS-01, selisih dengan tahun lalu, target), panel anggaran, rekap DTSEN triwulan terbaru (terdata, Desil 1, Desil 1–4, 5 kelurahan Desil 1 terbanyak), berkas terbaru. Statistik (`poverty-statistics.js`): tab Tahunan (tabel tahun × indikator, grafik garis dengan garis target putus-putus, Excel) dan Triwulanan (`poverty-quarterly.js`: pilih periode, wilayah kota/kecamatan/kelurahan, satuan; rangkuman dengan perubahan dari triwulan sebelumnya, komposisi desil, tren keluarga, individu dan tiap desil, perbandingan antarwilayah berdasar porsi, tabel rinci, Excel; data dari `/api/kemiskinan/quarterly`). Indikator polaritas netral (garis kemiskinan) tidak dinilai.
- [x] `/poverty` dan `/poverty/<path>` dialihkan 301 ke `/kemiskinan[/path]` beserta query.

## Publik / Stunting (`/stunting/*`)
- [x] Header sendiri ("Stunting Kota Tegal") dengan navigasi Dashboard · Statistik · Anggaran · Data Dukung dan tombol kembali ke portal. Dari portal, kartu ajakan **Data Stunting Kota Tegal** ada di Dashboard `/` di bawah judul (latar hijau toska, ikon, prevalensi stunting dan cakupan penimbangan bulan terakhir dari `/api/stunting/summary` lewat `portal-tematik.js`, tombol "Buka Data Stunting"; seluruh kartu dapat diklik; tanpa data angka disembunyikan; `apbd.css?v=38`) (tombol navigasi ke-9 membuat navigasi publik terlipat di 1280 px, jadi tidak ditambahkan ke navigasi).
- [x] Helper bersama `stunting-common.js` (`window.Stunting`: format angka/persen/rupiah, badge status, grafik garis SVG dengan tabel tersembunyi untuk pembaca layar, bilah horizontal, item file, state URL). Gaya di `stunting.css` (memakai variabel `apbd.css`).
- [x] Dashboard (`stunting-dashboard.html` + `.js`): kartu prevalensi stunting, jumlah balita stunting, cakupan D/S, underweight, wasting, gizi buruk (selisih poin vs bulan sebelumnya), kartu target tahun berjalan dari dokumen tematik "Stunting" (indikator bernama prevalensi stunting; capaian survei terakhir), tren 12 bulan, 5 kelurahan prevalensi tertinggi, ringkasan anggaran, status data semesteran, dokumen terbaru. Catatan sumber e-PPGBM ≠ survei SSGI/SKI selalu tampil.
- [x] Statistik (`stunting-statistics.html` + `.js`), tab Bulanan/Semesteran/Tahunan dengan state di URL (`?tab=&year=&month=&level=&sort=&detail=&period=&source=&district=`): tabel per kecamatan/puskesmas/kelurahan (rincian BB/U, TB/U, BB/TB opsional), unduh Excel, PDF resmi bulan itu, dan **Cetak / PDF** (cetak browser, A4 lanskap; navigasi, filter, dan grafik disembunyikan), tren tahun; tabel semesteran dialihkan (baris = indikator, kolom = kelurahan + total + total semester lain); rekap tahunan + series dokumen tematik indikator "Stunting" bila ada.
- [x] Anggaran (`stunting-budget.html` + `.js`, dipakai juga `/kemiskinan/anggaran`): tanpa pilihan tahun/tahapan; server memilih tahun terbesar yang punya tahapan "Penetapan APBD" (nama persis) dan sub kegiatan bertanda modul (`default_budget_view`). Isi: rangkuman dan **Daftar tagging sub kegiatan/paket pekerjaan** memakai komponen bersama `tagging-view.js` (sama dengan halaman Tagging, jenis tagging dikunci ke modul, Excel/PDF dari komponen), panel Anggaran per perangkat daerah setinggi 10 baris lalu digulir. Perkembangan antar tahun dihapus. Keadaan kosong per `reason` (`no_budget|no_penetapan|no_tagging_type|no_tagged_subactivity`).
- [x] Data Dukung (`stunting-files.html` + `.js`): filter tahun, jenis (PDF bulanan, data semesteran, dokumen), pencarian; dikelompokkan per jenis. Excel bulanan tidak tampil (PDF bertanda tangan adalah versi resmi).
- [x] Diperiksa di 1280 px dan 375 px tanpa gulir horizontal halaman; tabel lebar bergulir di dalam kotaknya.

## Admin / Data Tematik (`/admin/tematik/stunting` [juga `/admin/stunting`, `/admin/tematik`] dan `/admin/tematik/kemiskinan`, `stunting-admin.html` + `stunting-admin.js`)
- [x] Satu halaman untuk semua modul; modul diambil dari path, pemilih **Modul** memuat ulang ke path modul lain dengan bagian (hash) yang sama sehingga menu samping (Data Tematik → Stunting/Kemiskinan) menandai modul yang benar. Elemen yang tidak berlaku untuk modul (`data-modules`) disembunyikan. Tab **Unggah data** berlaku untuk kedua modul.
- [x] Kemiskinan: Kelengkapan berisi status anggaran (tagging bernama "miskin"), tombol **Siapkan indikator kemiskinan** (membuat dokumen tematik + 8 indikator KMS-01..08 bila belum ada) lalu tabel status pengisian per indikator untuk tahun terpilih, dan kisi Triwulan I–IV (jumlah keluarga/individu, Ganti data, **Rincian** per kecamatan/kelurahan dan desil, unduh Excel, Hapus); tab Unggah data menerima rekap DTSEN (Periksa → Terapkan, periode diusulkan dari tanggal di nama file); Dokumen pendukung dan Pengaturan anggaran terpisah dari Stunting; Wilayah sama. Tombol "Lihat halaman publik" mengarah ke `/kemiskinan`.
- [x] Menu "Data Stunting" di sidebar semua halaman admin. Bagian dipilih lewat tab (`role=tablist`, panah/Home/End; state di hash URL; hash lama `#pdf`/`#files` diarahkan ke Unggah): Kelengkapan data (catatan status anggaran stunting tahun itu, grid 12 bulan + tabel semester × kota/kecamatan × 3 form; tombol unggah data/PDF membuka form unggah dengan periode terisi, hapus laporan), **Unggah data dan PDF resmi** (satu form; jenis dipilih dari ekstensi: `.pdf` → tombol "Unggah PDF resmi" untuk periode terpilih, `.xlsx/.mhtml/.html` → `POST /detect` mengisi jenis data dan bulan/tahun dari judul file, lalu Periksa → Terapkan; bila periode datang dari Kelengkapan, tebakan tidak menimpa tetapi memberi peringatan jika berbeda; nama kelurahan tak dikenal bisa **dijadikan alias**; di bawahnya daftar file data dan PDF: publik/privat, unduh, hapus, riwayat versi), Dokumen pendukung (form + daftar dokumen di bawahnya), Wilayah (tabel baca saja: No, Puskesmas, Kelurahan + jumlah alias, Kecamatan; nama mengikuti sub unit Perangkat Daerah, tanpa tombol sinkron), Pengaturan anggaran.


## Dev2: ringkasan Tagging, komponen bersama, kartu Dashboard
- [x] **Tagging** (`/tagging`, `tagging.html` + `tagging.js` + `tagging-view.js`): `tagging.js` hanya mengurus pemilih tahun/jenis/tahapan; rangkuman, pohon Sub Unit > Sub Kegiatan > Paket, cari, pagination, Excel, PDF ada di `tagging-view.js` (`PPM.createTaggingView`, dipakai juga halaman Anggaran tematik). Rangkuman: baris 1 Perangkat Daerah · Program · Sub Kegiatan; baris 2 Anggaran · Porsi dari total APBD · Realisasi Total · Persentase Realisasi; baris 3 per triwulan. Ekspor memuat juga jumlah Sub Unit dan Paket.
- [x] **Dashboard** (`/`): dua kartu ajakan bertumpuk, Data Stunting dan Data Kemiskinan (varian biru `.is-poverty`; angka KMS-01 dan KMS-02 dari `/api/kemiskinan/summary`); skrip `portal-tematik.js`.

## Admin / Penataan (P-G)
- [x] Audit 12 halaman admin di 1280 dan 375 px: tanpa overflow horizontal, tanpa galat JS. Tiap halaman sudah memuat form dan daftar pada halaman yang sama (Sub Kegiatan: unggah + riwayat + data; Tagging: unggah + daftar; Tahapan/Jenis tagging, Perangkat Daerah, Referensi: form di atas tabel).
- [x] Lebar kolom: kelas `col-fit` (selebar isi, tidak membungkus) dan `col-name` (mengambil sisa ruang) dipasang di tabel unggahan file, riwayat impor, Dashboard admin, Realisasi, Tahapan, Katalog, Perangkat Daerah. Sebelumnya kolom dibagi sama rata (mis. kolom Tipe MIME sempit memanjang ke bawah). Kolom Tipe file kini berlabel (Excel/PDF/Word) dengan tipe lengkap di tooltip.
- [x] Sidebar admin di HP (<= 620 px) terlipat menjadi tombol **Menu admin** (kotak centang CSS, tanpa JS, dapat dioperasikan keyboard); tinggi header turun dari ~540 px menjadi ~120 px.

## Sub tagging (admin dan publik)
- [x] Tahapan dan Jenis Tagging: panel **Sub Tagging** per jenis tagging (tambah, ubah, hapus).
- [x] Tagging Sub Kegiatan (admin): tiap jenis tagging yang dicentang menampilkan pilihan sub tagging (boleh lebih dari satu); tombol **Unduh template** (kosong atau terisi) di bagian impor.
- [x] Halaman Tagging: panel "Anggaran per sub tagging" (tombol Lihat daftar menyaring), lencana sub tagging di daftar, kolom Sub Tagging di Excel/PDF.

## Tabel Realisasi (publik dan admin)
- [x] Publik: header dua tingkat (Target Tahun N, Anggaran, grup "Target dan Capaian <periode>": Target, Realisasi, % Kinerja, Realisasi Anggaran, % Realisasi); kolom No, Kode, dan nama beku di kiri; gulir horizontal; tanpa Keterangan.
- [x] Admin: kolom % Realisasi ditambah; Keterangan dan Bukti tetap hanya di admin.
- [x] Pohon Sub Unit > Program > Kegiatan > Sub Kegiatan dengan tombol lipat/buka per baris (publik); admin memakai pohon yang sama dengan filter tingkat.

## Upload realisasi banyak file (admin)
- [x] Kotak pilih file menerima beberapa file sekaligus; hasil tiap file (jumlah sub unit, baris, peringatan, atau galat) tampil sebagai daftar.

## Hapus data (admin)
- [x] Realisasi: tombol **Hapus** per file di "File yang diunggah" (data tidak ikut terhapus) dan **Hapus data periode ini** (hitung dulu, konfirmasi dengan jumlah, lalu hapus).
- [x] Tagging Sub Kegiatan: **Hapus semua tagging** untuk tahun terpilih, atau hanya jenis tagging yang dipilih di filter (hitung dulu, konfirmasi dengan jumlah).
