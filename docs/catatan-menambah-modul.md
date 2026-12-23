# Menambah Modul Baru di `dbutil`

Toolkit ini sengaja dibuat kecil: setiap subcommand adalah **satu file Python mandiri** di
`dbutil/`, tanpa dependency pihak ketiga. Sebuah modul harus bisa dipakai dua cara:

1. sebagai library: `from dbutil.<modul> import ...`
2. sebagai CLI: `python -m dbutil.<modul> ...`

CLI utama (`python -m dbutil`) hanya meneruskan argumen ke `main()` modul yang dipilih,
melalui registry `MODULES` di `dbutil/__main__.py`.

## Kontrak sebuah modul

| Bagian | Wajib | Keterangan |
| --- | --- | --- |
| `main(argv: list[str] \| None = None) -> int` | ya | `argv` = argumen setelah nama modul; nilai balik = exit code |
| `argparse.ArgumentParser(prog="python -m dbutil.<modul>")` | ya | `-h`/`--help` harus berfungsi |
| `if __name__ == "__main__": raise SystemExit(main())` | ya | agar file bisa dijalankan langsung |
| entri di `MODULES` (`dbutil/__main__.py`) | ya | deskripsi singkatnya tampil di `python -m dbutil --help` |
| `tests/test_<modul>.py` | ya | `unittest`, memakai SQLite in-memory atau file sementara |
| dependency pihak ketiga | **tidak** | hanya standard library + `sqlite3` |

Konvensi exit code yang dipakai modul-modul yang ada:

| Exit code | Arti | Contoh |
| --- | --- | --- |
| `0` | sukses / sehat | `conn_check` pada DB bersih |
| `1` | selesai, tetapi ada masalah yang ditemukan | `validate` menemukan baris invalid |
| `2` | usage error / input tidak bisa dibaca | `--rule` tidak lengkap, file CSV tidak ada |

## Kerangka modul

```python
"""dbutil.contoh -- satu kalimat tentang tugas modul ini."""

from __future__ import annotations

import argparse

__all__ = ["main"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m dbutil.contoh",
        description="Deskripsi singkat yang muncul di --help.",
    )
    parser.add_argument("path", help="file yang diproses")
    args = parser.parse_args(argv)

    print(f"memproses {args.path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
```

## Mendaftarkan subcommand

Tambahkan satu baris di `dbutil/__main__.py`:

```python
MODULES = {
    "contoh": "Deskripsi satu baris untuk --help",
    # modul lain...
}
```

Setelah itu `python -m dbutil contoh --help` akan diteruskan ke `main(["--help"])`
milik modul `contoh`.

## Verifikasi

```bash
python -m dbutil --help
python -m dbutil contoh --help
python -m unittest tests.test_contoh -v
python -m unittest discover -s tests      # seluruh suite
```

## Checklist

- [ ] File baru di `dbutil/<modul>.py` dengan docstring modul dan `__all__`.
- [ ] `main(argv=None) -> int` dan `argparse` dengan `prog` yang benar.
- [ ] Terdaftar di `MODULES` (`dbutil/__main__.py`).
- [ ] Test di `tests/test_<modul>.py` (in-memory / SQLite sementara, tanpa file nyata).
- [ ] Tidak menambah dependency pihak ketiga.
- [ ] `python -m unittest discover -s tests` lulus semua (112 test saat catatan ini ditulis).
- [ ] Tabel modul di README bagian "Why" diperbarui bila modul menyediakan fitur baru.
