# Dummy CSV and Excel verification report

## Test files

Four minimal fixtures are in `tests/fixtures/dummy_uploads/`:

- `standard.csv` and `submission.csv`
- `standard.xlsx` and `submission.xlsx`

Each pair has matching `Name` and `Amount` columns and representative rows with
the same data types.

## What ran

`tests/file_management/test_dummy_uploads_end_to_end.py` exercised both pairs
against the isolated PostgreSQL `TEST_DATABASE_URL`:

1. Upload the standard.
2. Activate it and persist its standard-version/current pointers.
3. Upload the corresponding submission.
4. Retrieve both files and validate the submission against the current standard.
5. Check for a pending review created for the submission.

## Result

Both CSV and XLSX flows passed. Each validation returned `PASSED` with no issues,
and each submission received a `PENDING_REVIEW` row referencing the exact
standard version used. The full backend suite then passed: **130 passed, 0
skipped**.

The test injects temporary local storage so it does not create B2 objects. It
verifies CSV/XLSX parsing, PostgreSQL metadata/version/review behavior, and
validation. It does not verify live B2 credentials or HTTP authorization in a
browser. Those remain separate checks.

Run again with:

```powershell
uv run pytest tests/file_management/test_dummy_uploads_end_to_end.py
uv run pytest
```
