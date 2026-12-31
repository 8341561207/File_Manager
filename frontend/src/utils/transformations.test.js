import assert from "node:assert/strict";
import test from "node:test";

import { applyColumnTransformation } from "./transformations.js";

test("decimal transformations match backend rounding and truncation", () => {
  assert.equal(applyColumnTransformation("2.675", "float_2"), 2.68);
  assert.equal(applyColumnTransformation("-2.675", "float_2"), -2.68);
  assert.equal(applyColumnTransformation("1.9e2", "integer"), 190);
  assert.equal(
    applyColumnTransformation("9007199254740993", "integer"),
    "9007199254740993"
  );
  assert.equal(applyColumnTransformation("0x10", "integer"), "0x10");
});

test("date transformation validates dates and preserves the source date", () => {
  assert.equal(applyColumnTransformation("02/03/2024", "date_iso"), "2024-03-02");
  assert.equal(
    applyColumnTransformation("2024-01-01T00:30:00+05:00", "date_iso"),
    "2024-01-01"
  );
  assert.equal(applyColumnTransformation("2024-02-31", "date_iso"), "2024-02-31");
  assert.equal(
    applyColumnTransformation("2024-01-01T25:30:00+05:00", "date_iso"),
    "2024-01-01T25:30:00+05:00"
  );
  assert.equal(applyColumnTransformation("03-xyz-2024", "date_iso"), "03-xyz-2024");
  assert.equal(applyColumnTransformation("March 1, 2024", "date_iso"), "March 1, 2024");
});
