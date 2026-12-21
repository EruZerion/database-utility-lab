# database-utility-lab

Small, dependency-free utilities for everyday SQLite and CSV work, written in
plain Python (standard library + `sqlite3` only).

[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](#requirements)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-unittest-lightgrey)](#testing)

No third-party packages, no network access, no telemetry: everything runs
offline against files you point it at.

---

## 📸 Preview

![preview](docs/preview-database-utility-lab.png)

Keluaran nyata dari `python -m dbutil.conn_check demo.db` dan `python -m dbutil.validate examples/data.csv --rule email=required --rule email=email --rule signup_date=date --rule age=range:0:120`.

## Why

Most "database helpers" are either a 2 000-line ORM or a shell one-liner that
silently mangles your data. This project is a set of small, testable modules
that do one job each and report problems clearly:

| Module | Job |
| --- | --- |
| `dbutil.sql_format` | Format SQL: uppercase keywords, indent clauses, preserve literals and comments |
| `dbutil.schema_docs` | Introspect an SQLite schema (tables, columns, PK/FK, indexes) and export Markdown |
| `dbutil.conn_check` | Check a SQLite file is openable, readable, writable and passes `integrity_check` |
| `dbutil.csv_to_sql` | Parse a CSV, infer column types, emit `CREATE TABLE` + parameterized batched `INSERT`s |
| `dbutil.validate` | Validate rows (required, email, ISO date, integer/float, numeric range) with structured errors |
| `dbutil.backup_check` | Pre-backup checklist, safe copy via the SQLite backup API, verified with `integrity_check` |

## Requirements

- Python 3.10 or newer (developed and tested on Python 3.14)
- SQLite through the standard-library `sqlite3` module
- No pip installs. Ever.

## Install

```bash
git clone https://github.com/EruZerion/database-utility-lab.git
cd database-utility-lab
python -m unittest discover -s tests -v   # sanity check
```

The package is used directly from the checkout (no build step):

```bash
python -m dbutil --help
python -m dbutil sql_format --help
```

You can also put the repository root on `PYTHONPATH` and import the modules
from your own scripts:

```python
from dbutil.conn_check import check_database

report = check_database("examples/demo.db")
print(report.integrity, report.table_count)
```

## Quick start with the demo database

```bash
mkdir -p examples
python -c "import sqlite3; c=sqlite3.connect('examples/demo.db'); c.executescript(open('examples/dummy.sql', encoding='utf-8').read()); c.close()"
python -m dbutil conn_check examples/demo.db
python -m dbutil schema_docs examples/demo.db -o SCHEMA.md
python -m dbutil backup_check examples/demo.db backups/
```

## Usage

Every module works both as a library (`from dbutil.<module> import ...`) and
as a CLI (`python -m dbutil.<module> ...`).

### 1. SQL formatter

```bash
python -m dbutil.sql_format query.sql
python -m dbutil.sql_format query.sql --indent 2
python -m dbutil.sql_format query.sql --in-place
cat query.sql | python -m dbutil.sql_format
```

Input:

```sql
select id, name from users where active = 1 and role = 'admin' order by name desc limit 10;
```

Output:

```sql
SELECT id,
    name
FROM users
WHERE active = 1
    AND role = 'admin'
ORDER BY name DESC
LIMIT 10;
```

String literals (`'from where'`), quoted identifiers (`"select"`, `` `x` ``,
`[y]`), `--` line comments and `/* block comments */` are copied through
untouched. Indentation is configurable (`indent` argument or `--indent` /
`--indent-str` flags).

### 2. Schema documentation

```bash
python -m dbutil.schema_docs examples/demo.db
python -m dbutil.schema_docs examples/demo.db --title "Shop schema" -o SCHEMA.md
```

```python
from dbutil.schema_docs import introspect, to_markdown
import sqlite3

conn = sqlite3.connect("examples/demo.db")
schema = introspect(conn, source="demo.db")
print(to_markdown(schema, title="Shop schema"))
```

For each table or view it reports columns (type, nullability, default,
primary-key membership), foreign keys with `ON DELETE` / `ON UPDATE`
actions, indexes (unique flag, origin, indexed columns) and, for views, the
original `CREATE VIEW` statement.

### 3. Connection / integrity check

```bash
python -m dbutil.conn_check examples/demo.db
python -m dbutil.conn_check examples/demo.db --read-only
python -m dbutil.conn_check examples/demo.db --json
```

```python
from dbutil.conn_check import check_database

report = check_database("examples/demo.db")
assert report.passed, report.render()
print(report.table_count, report.integrity)
```

Checks performed, in order: the file exists and is a regular file, it starts
with the SQLite header, it can be opened, `sqlite_master` is readable,
`PRAGMA integrity_check` returns `ok`, and (unless `--read-only`) a write
probe inside a rolled-back savepoint succeeds. Errors are returned as clear
messages in the report instead of raw tracebacks.

Exit codes: `0` healthy, `1` warnings only (e.g. read-only file), `2` errors.

### 4. CSV to SQL

```bash
python -m dbutil.csv_to_sql examples/data.csv --table people --dry-run
python -m dbutil.csv_to_sql examples/data.csv --table people
python -m dbutil.csv_to_sql examples/data.csv --table people --insert-only -o inserts.sql
python -m dbutil.csv_to_sql examples/data.csv --table people --load examples/demo.db
```

`--dry-run` prints the inferred schema only:

```
table: people
rows:  5
columns:
  - name: TEXT NULL
  - email: TEXT NULL
  ...
```

Type inference is per column: `INTEGER` when every non-empty value is an
integer, `REAL` when every value is numeric, `TEXT` otherwise. Values with a
leading zero (`007`) force `TEXT` so zip codes and padded IDs keep their
zeros. Empty cells become `NULL`.

Generated SQL is safe: identifiers are double-quoted (and header names are
normalized to `snake_case`, deduplicated and de-reserved), and `INSERT`
statements are parameterized and batched:

```sql
INSERT INTO "people" ("name", "email") VALUES (?, ?), (?, ?);
-- values:
  ('Ada Dummy', 'ada.dummy@example.com'),
  ('Budi Contoh', 'budi.contoh@example.com')
```

Use `--load DB` to execute the generated statements with
`cursor.executemany` (`to_sql_script()` emits fully literal SQL for replay
with the `sqlite3` shell if you prefer).

### 5. Row validation

```bash
python -m dbutil.validate examples/data.csv \
    --rule email=required \
    --rule email=email \
    --rule signup_date=date \
    --rule age=range:0:120
```

Available rules: `required`, `email`, `date` (ISO `YYYY-MM-DD`, real calendar
date), `int`, `float`, `range:MIN:MAX`. Rules can be repeated per column.

```
rows checked: 5
valid:        3
invalid:      2
errors:
  row 5 [email] email: value is not a valid email address (value='not-an-email')
  row 5 [signup_date] date: value is not a real calendar date (value='2025-13-40')
  row 5 [age] range: value 150 is outside [0, 120] (value='150')
  row 6 [email] required: value is required (value='')
```

`--json` emits a machine-readable report (`total_rows`, `valid_rows`,
`invalid_rows`, `errors_by_rule`, per-error `row`/`column`/`rule`/`value`/
`message`). In Python, `validate_rows()` returns a `ValidationReport` object.
Exit code is `1` when any row is invalid, `2` for usage errors.

### 6. Backup checklist and verified backup

```bash
python -m dbutil.backup_check examples/demo.db --check
python -m dbutil.backup_check examples/demo.db backups/demo-copy.db
python -m dbutil.backup_check examples/demo.db backups/          # timestamped name
python -m dbutil.backup_check examples/demo.db backups/demo-copy.db --verify-only
```

Before copying, the checklist verifies: the source exists and is a regular,
non-empty file with a SQLite header, it opens read-only, `integrity_check`
passes, it contains tables, there are no leftover `-wal`/`-shm`/`-journal`
files (warning only) and the destination has enough free space.

The copy itself uses the online backup API (`sqlite3.Connection.backup`), so
it is consistent even while the database is in use, and the copy is verified
afterwards with `integrity_check` plus a table-count comparison against the
source.

## Demo database schema

`examples/dummy.sql` creates a tiny stationery shop database with fictional
data (loaded into `examples/demo.db`, which is git-ignored):

```
customers ──< orders ──< order_items >── products
     │                       │
     └── v_customer_totals   └── (composite PK: order_id, product_id)
```

| Table | Columns | Notes |
| --- | --- | --- |
| `customers` | `id` PK, `full_name`, `email` UNIQUE, `city`, `signup_date` | 3 dummy rows |
| `products` | `id` PK, `sku` UNIQUE, `name`, `price` CHECK ≥ 0, `in_stock` | 3 dummy rows |
| `orders` | `id` PK, `customer_id` FK → `customers.id` ON DELETE CASCADE, `ordered_at`, `status` CHECK | 4 dummy rows |
| `order_items` | `order_id` FK, `product_id` FK, `quantity` CHECK > 0 | composite PK |
| `v_customer_totals` | view over `customers` + `orders` | demo view |

Indexes: `idx_orders_customer`, `idx_orders_status`, `idx_products_sku`
(unique).

`examples/data.csv` (5 rows) is intentionally messy: one invalid email, one
impossible date, one out-of-range age and one empty cell, so the validator
and the type inference have something to chew on. `examples/products.csv` is
a clean CSV.

## Safety notes

- **Dummy data only.** Every example uses fictional people ("Ada Dummy",
  "Budi Contoh"), `example.com` addresses and made-up SKUs. No real personal
  data is included.
- **No credentials.** The toolkit never asks for, stores or logs passwords,
  tokens or connection strings; SQLite file access is all it needs.
- **No network.** Nothing here opens a socket.
- **Read-only by default where possible.** `schema_docs` and the integrity
  checks open the database with `mode=ro`; only the write probe and backup
  destination need write access.
- **Parameterized SQL.** `csv_to_sql` uses `?` placeholders for inserts and
  quotes every identifier, so CSV contents cannot break out of a statement.
- Check your backups before you need them: `backup_check` refuses to
  overwrite an existing file unless you pass `--force`.

## Testing

The test suite uses `unittest` only, with in-memory and temporary SQLite
databases:

```bash
python -m unittest discover -s tests -v
```

112 tests, all passing (timing depends on your machine):

```
Ran 112 tests in 1.052s

OK
```

Run a single module's tests:

```bash
python -m unittest tests.test_backup_check -v
```

## Project layout

```
database-utility-lab/
├── dbutil/
│   ├── __init__.py
│   ├── __main__.py         # python -m dbutil <module> ...
│   ├── sql_format.py
│   ├── schema_docs.py
│   ├── conn_check.py
│   ├── csv_to_sql.py
│   ├── validate.py
│   └── backup_check.py
├── examples/
│   ├── dummy.sql           # demo schema + dummy rows
│   ├── data.csv            # deliberately messy CSV
│   └── products.csv        # clean CSV
├── tests/
│   ├── test_sql_format.py
│   ├── test_schema_docs.py
│   ├── test_conn_check.py
│   ├── test_csv_to_sql.py
│   ├── test_validate.py
│   └── test_backup_check.py
├── README.md
├── LICENSE
├── CONTRIBUTING.md
├── SECURITY.md
├── CODE_OF_CONDUCT.md
└── .gitignore
```

## Roadmap

- [x] SQL formatter with configurable indentation
- [x] Schema introspection and Markdown export
- [x] Connection / integrity checks
- [x] CSV to SQL with type inference and parameterized inserts
- [x] Structured row validation
- [x] Pre-backup checklist and verified backups
- [ ] `--dialect` support in the formatter (PostgreSQL/MySQL keyword sets)
- [ ] Schema diff between two databases
- [ ] CSV/JSON/JSONL output for validation reports
- [ ] Scheduled backup rotation helper

## Contributing

Issues and pull requests are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md).
Everyone taking part agrees to the [Code of Conduct](CODE_OF_CONDUCT.md).

## Security

Please read [SECURITY.md](SECURITY.md) before reporting a vulnerability.

## License

MIT © 2026 EruZerion. See [LICENSE](LICENSE).
