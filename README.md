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
