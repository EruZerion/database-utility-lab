# Aturan Validasi Baris CSV

`dbutil.validate` memeriksa baris CSV terhadap aturan per kolom dan melaporkan setiap temuan sebagai record terstruktur (`row`, `column`, `rule`, `value`, `message`). Modul ini bisa dipakai sebagai CLI (`python -m dbutil.validate`) atau sebagai pustaka (`validate_rows`).

## Aturan yang tersedia

Registry `RULES` di `dbutil/validate.py` berisi enam aturan. Aturan tanpa parameter tambahan, kecuali `range` yang butuh dua parameter (`range:MIN:MAX`).

| Aturan | Parameter | Nilai kosong (blank) | Contoh pemakaian | Pesan saat gagal |
| --- | --- | --- | --- | --- |
| `required` | - | **gagal** | `email=required` | `value is required` |
| `email` | - | lolos | `email=email` | `value is not a valid email address` |
| `date` | - | lolos | `signup_date=date` | `value is not an ISO date (YYYY-MM-DD)` / `value is not a real calendar date` |
| `int` | - | lolos | `umur=int` | `value is not an integer` |
| `float` | - | lolos | `harga=float` | `value is not a number` |
| `range` | `MIN:MAX` | lolos | `age=range:0:120` | `value 150 is outside [0, 120]` / `value is not numeric and cannot be range-checked` |

Catatan perilaku yang penting:

- "Blank" berarti `None` atau string kosong/spasi. Selain `required`, semua aturan meloloskan nilai blank.
- `date` memeriksa format `YYYY-MM-DD` lebih dulu, lalu memvalidasi tanggal kalender sungguhan lewat `datetime.date.fromisoformat` (jadi `2025-13-40` ditolak).
- `int` dan `float` menolak `bool`, dan `int` menerima string yang bisa dikonversi (`"29"`).
- `range` melempar error pemakaian bila jumlah parameter bukan dua atau `MIN > MAX` (exit code `2`), bukan error baris.
- Satu kolom boleh punya beberapa aturan; aturan dijalankan sesuai urutan yang diberikan.
- Kolom yang tidak ada di baris tetap dilaporkan sebagai error `required` dengan pesan `column is missing from the row`, apa pun aturan yang diminta.

## Contoh CLI

```bash
python -m dbutil.validate examples/data.csv \
    --rule email=required \
    --rule email=email \
    --rule signup_date=date \
    --rule age=range:0:120
```

Keluaran nyata dari `examples/data.csv` (5 baris data, header = baris 1):

```text
rows checked: 5
valid:        3
invalid:      2
errors:
  row 5 [email] email: value is not a valid email address (value='not-an-email')
  row 5 [signup_date] date: value is not a real calendar date (value='2025-13-40')
  row 5 [age] range: value 150 is outside [0, 120] (value='150')
  row 6 [email] required: value is required (value='')
```

Exit code: `0` bila tidak ada error, `1` bila ada baris invalid, `2` untuk usage error atau file tidak bisa dibaca.

Dengan `--json`, laporan yang sama keluar sebagai JSON:

```json
{
  "total_rows": 5,
  "valid_rows": 3,
  "invalid_rows": 2,
  "errors_by_rule": {
    "date": 1,
    "email": 1,
    "range": 1,
    "required": 1
  },
  "errors": [
    {
      "row": 5,
      "column": "email",
      "rule": "email",
      "value": "not-an-email",
      "message": "value is not a valid email address"
    },
    {
      "row": 5,
      "column": "signup_date",
      "rule": "date",
      "value": "2025-13-40",
      "message": "value is not a real calendar date"
    },
    {
      "row": 5,
      "column": "age",
      "rule": "range",
      "value": "150",
      "message": "value 150 is outside [0, 120]"
    },
    {
      "row": 6,
      "column": "email",
      "rule": "required",
      "value": "",
      "message": "value is required"
    }
  ]
}
```

## Contoh sebagai pustaka

```python
from dbutil.validate import validate_rows

rows = [
    {"email": "ada.dummy@example.com", "age": "29"},
    {"email": "not-an-email", "age": "150"},
]
report = validate_rows(
    rows, {"email": ["required", "email"], "age": ["range:0:120"]}
)
print(report.render())
print(report.to_dict()["errors_by_rule"])
```

Keluaran (nomor baris mulai dari `2`, karena baris pertama dianggap header):

```text
rows checked: 2
valid:        1
invalid:      1
errors:
  row 3 [email] email: value is not a valid email address (value='not-an-email')
  row 3 [age] range: value 150 is outside [0, 120] (value='150')
{'email': 1, 'range': 1}
```

## Checklist

- [ ] Setiap kolom yang ingin diperiksa sudah punya `--rule` (format `KOLOM=ATURAN[:PARAM]`).
- [ ] `required` ditambahkan untuk kolom wajib; aturan lain meloloskan nilai kosong.
- [ ] `range` selalu memakai dua parameter dan `MIN <= MAX`.
- [ ] Nama kolom cocok dengan header CSV (modul memberi peringatan di stderr bila tidak).
- [ ] Exit code diperiksa di skrip otomatis: `0` sehat, `1` ada temuan, `2` salah pemakaian.
- [ ] `python -m unittest tests.test_validate -v` lulus setelah modul diubah.
