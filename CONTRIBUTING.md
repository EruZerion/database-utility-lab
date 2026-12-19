# Contributing to database-utility-lab

Thanks for taking a look. This project stays deliberately small: standard
library only, no network, one job per module.

## Ground rules

- **No third-party dependencies.** `sqlite3`, `csv`, `json`, `argparse`,
  `re`, `unittest` and friends are fine; `pip install` is not.
- **Python 3.10+ syntax** and `from __future__ import annotations` at the top
  of every module.
- **Tests are mandatory** for behavior changes. Use in-memory databases
  (`sqlite3.connect(":memory:")`) or temporary directories
  (`tempfile.TemporaryDirectory()`), never a shared file on disk.
- **Never commit real data.** Examples use fictional records and
  `example.com` addresses only.
- Keep functions small and documented with docstrings; type hints are
  expected on public functions.

## Development workflow

```bash
git clone https://github.com/EruZerion/database-utility-lab.git
cd database-utility-lab

# run the whole suite
python -m unittest discover -s tests -v

# run one module
python -m unittest tests.test_validate -v

# try a module against the demo data
python -m dbutil.csv_to_sql examples/data.csv --dry-run
```

## Adding a validation rule

1. Write a `_rule_<name>(value, column, *params)` function in
   `dbutil/validate.py` that returns `None` when the value is valid or a
   short human-readable message when it is not.
2. Register it in the `RULES` dict.
3. Add tests in `tests/test_validate.py` covering valid, invalid and blank
   values.
4. Document the rule in `README.md`.

## Pull requests

- One topic per PR, with a short description of the problem and the fix.
- Include the exact test output in the PR description.
- Make sure `python -m unittest discover -s tests -v` is green.
- Update `README.md` when you change a CLI or a public function.

## Commit messages

Imperative mood, short subject, optional body explaining *why*:

```
csv_to_sql: keep leading-zero values as TEXT

Zip codes like 007 were being coerced to integers and losing their
zeros. infer_type now returns TEXT for code-like numeric values.
```

## Reporting bugs

Open an issue with: what you ran, what you expected, what happened, your
Python version (`python --version`) and, if possible, a minimal CSV/SQL
snippet that reproduces it. Please do not attach real databases.
