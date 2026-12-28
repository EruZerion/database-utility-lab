# Panduan Penggunaan Modul sebagai Pustaka Python

Semua modul di `dbutil/` bisa dipakai dua cara: sebagai CLI (`python -m dbutil.<modul>`) dan sebagai pustaka Python (`from dbutil.<modul> import ...`). Panduan ini menjelaskan cara meng-import setiap modul dan fungsi yang paling berguna.

## Cara Menambahkan Repo ke PYTHONPATH

Dari direktori repo, jalankan skrip Python dengan `PYTHONPATH=.` (atau letakkan repo root di `sys.path`):

```bash
python -c "from dbutil.conn_check import check_database; print('ok')"
```

Dari luar repo, set path:

```bash
PYTHONPATH="/path/ke/repo" python -c "from dbutil.conn_check import check_database; print('ok')"
```

## Modul dan Fungsi Utama

| Modul | Fungsi | Cara dipanggil dari Python |
| --- | --- | --- |
| `dbutil.sql_format` | Format SQL | `format_sql(text, indent=4) -> str` |
| `dbutil.schema_docs` | Introspeksi skema SQLite | `introspect(conn, source=...) -> Schema`, `to_markdown(schema, title=...)` |
| `dbutil.conn_check` | Cek integritas koneksi SQLite | `check_database(path, read_only=False) -> CheckReport` |
| `dbutil.csv_to_sql` | CSV ke SQL dengan tipe yang diinfer | `csv_to_sql(csv_text, table, ...) -> GeneratedSQL`, `load_script(cursor, sql)` |
| `dbutil.validate` | Validasi baris CSV | `validate_rows(rows, rules) -> ValidationReport` |
| `dbutil.backup_check` | Checklist backup + backup terverifikasi | `backup_check(source, destination) -> BackupResult` |

## Contoh: Memeriksa Database dari Skrip Sendiri

```python
from dbutil.conn_check import check_database

report = check_database("examples/demo.db")
if not report.passed:
    print(report.render())
    raise SystemExit(1)
print(f"tables={report.table_count} integrity={report.integrity}")
```

## Catatan

- Semua fungsi menerima path sebagai `str` atau `pathlib.Path`; tidak ada koneksi global.
- Modul pembaca database (`schema_docs`, `conn_check`, `backup_check`) membuka file secara otomatis; jangan mengirim kredensial di argumen.
- Untuk satu-satunya fungsi CLI, tetap gunakan CLI; pustaka diperlukan hanya bila ingin mengintegrasikan modul ke skrip lain.
