# Catatan: Backup SQLite yang Aman dan Terverifikasi

> `dbutil.backup_check` tidak sekadar menyalin file. Ia menjalankan checklist
> sebelum backup, menyalin lewat API backup SQLite, lalu memverifikasi hasilnya.
> `dbutil.conn_check` dipakai untuk pemeriksaan kesehatan file database secara
> umum. Dokumen ini merangkum perilaku keduanya sesuai kode di repo.

## 1. Kenapa Tidak Cukup `cp`

Menyalin file SQLite dengan `cp` saat database sedang dipakai bisa menghasilkan
salinan rusak: halaman bisa berubah di tengah proses, dan data terbaru mungkin
masih berada di file `-wal` / `-journal`, bukan di file utama.

API `sqlite3.Connection.backup()` menyalin database secara konsisten pada level
halaman, aman meskipun sumber sedang dibuka.

```python
src = sqlite3.connect("file:demo.db?mode=ro", uri=True)
dst = sqlite3.connect("backups/demo-2026.sqlite")
src.backup(dst)          # salinan konsisten
dst.close()
src.close()
```

## 2. Checklist Sebelum Backup

`pre_backup_checklist(source, destination_dir)` mengembalikan daftar
`ChecklistItem(name, ok, detail, fatal)`. Item dengan `fatal=False` hanya
peringatan.

| Pemeriksaan | Fatal | Kapan gagal |
|---|---|---|
| `source file exists` | ya | path tidak ditemukan |
| `source is a regular file` | ya | path adalah direktori atau device |
| `source is not empty` | ya | ukuran 0 byte |
| `source has a SQLite header` | ya | 16 byte pertama bukan `SQLite format 3\0` |
| `source opens read-only` | ya | file terkunci atau rusak saat dibuka |
| `integrity_check passes` | ya | `PRAGMA integrity_check` tidak mengembalikan `ok` |
| `source has tables` | ya | tidak ada tabel user (selain `sqlite_*`) |
| `no active -wal/-journal files` | **tidak** | ada `-wal`, `-shm`, atau `-journal` |
| `destination has free space` | ya | ruang bebas kurang dari `max(2 × ukuran, 1 MiB)` |

```bash
python -m dbutil.backup_check demo.db --check
```

Contoh keluaran nyata dari `examples/dummy.sql`:

```
[ok  ] source file exists: demo.db
[ok  ] source is a regular file
[ok  ] source is not empty: 49152 bytes
[ok  ] source has a SQLite header
[ok  ] source opens read-only
[ok  ] integrity_check passes: ok
[ok  ] source has tables: 4 table(s)
[ok  ] no active -wal/-journal files

checklist: PASS (8 checks)
```

Baris `destination has free space` (pemeriksaan ke-9) hanya muncul jika argumen
destination diberikan. Bila ada file `-wal`, baris sidecar berubah menjadi
`[warn] ...: found -wal` tanpa membuat checklist gagal.

## 3. Membuat dan Memverifikasi Backup

```bash
python -m dbutil.backup_check demo.db backups/demo-2026.sqlite
python -m dbutil.backup_check demo.db backups/            # nama otomatis bertimestamp
python -m dbutil.backup_check demo.db backups/demo-2026.sqlite --verify-only
python -m dbutil.backup_check demo.db backups/demo-2026.sqlite --json
```

Perilaku yang perlu diketahui:

- Destination yang sudah ada **ditolak** (tidak ditimpa), kecuali `--force`.
- Bila destination berupa direktori (atau argumen berakhir `/`), nama file dibuat
  otomatis: `<nama>-YYYYmmdd-HHMMSS.backup<ext>`. Untuk `--verify-only`, berikan
  path file backup secara eksplisit - direktori akan menghasilkan nama baru
  bertimestamp saat ini, bukan menemukan backup lama.
- Verifikasi berhasil hanya jika `integrity_check` di salinan bernilai `ok`
  **dan** jumlah tabel sumber = jumlah tabel salinan.
- Exit code: `0` sukses, `1` checklist/verifikasi gagal, `2` error argumen (argparse).

## 4. Dari Kode Python

```python
from dbutil.backup_check import create_backup, pre_backup_checklist

for item in pre_backup_checklist("demo.db", "backups"):
    print(("FAIL" if item.fatal and not item.ok else "warn" if not item.ok else "ok"),
          item.name, item.detail)

report = create_backup("demo.db", "backups/demo-2026.sqlite")
print(report.verified, report.source_tables, report.destination_tables)
if not report.ok or not report.verified:
    raise SystemExit(report.render())
```

`BackupReport` berisi `checklist`, `copied`, `source_integrity`,
`destination_integrity`, `source_tables`, `destination_tables`, `verified`,
`errors`, dan `warnings`; `to_json()` dan `render()` tersedia untuk laporan.

## 5. Hubungan dengan `conn_check`

`conn_check.check_database()` memeriksa header, keterbacaan, keterbaruan tulis
(lewat savepoint yang selalu di-rollback), `integrity_check`, dan daftar tabel.
Gunakan untuk diagnosis cepat sebelum memutuskan backup:

```bash
python -m dbutil.conn_check demo.db
python -m dbutil.conn_check demo.db --read-only --json
```

| Tool | Fokus | Menulis? |
|---|---|---|
| `conn_check` | kesehatan file database | probe tulis di-rollback |
| `backup_check --check` | kelayakan backup | tidak (buka read-only) |
| `backup_check <dest>` | salinan + verifikasi | menulis file backup baru |

## 6. Checklist Operasional

- [ ] Backup dijalankan saat aplikasi tetap hidup (jangan matikan untuk `cp`)
- [ ] Destination belum ada, atau `--force` dipakai dengan sadar
- [ ] Ada ruang disk minimal dua kali ukuran database
- [ ] File `-wal` aktif dicatat; backup tetap valid karena memakai API backup
- [ ] Laporan `--json` disimpan sebagai bukti (integrity + jumlah tabel)
- [ ] Backup lama dirotasi, bukan ditimpa diam-diam
- [ ] Backup sesekali dites dengan `--verify-only` dan dibuka kembali
