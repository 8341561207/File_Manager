export const DEFAULT_TRANSFORMATION_OPTIONS = [
  { id: "none", label: "None (original)", description: "Keep original cell values" },
  { id: "trim", label: "Trim whitespace", description: "Strip leading and trailing spaces" },
  { id: "uppercase", label: "UPPERCASE", description: "Convert text to uppercase" },
  { id: "lowercase", label: "lowercase", description: "Convert text to lowercase" },
  { id: "titlecase", label: "Title Case", description: "Capitalize the first letter of each word" },
  { id: "remove_spaces", label: "Remove spaces", description: "Remove all whitespace characters" },
  { id: "integer", label: "To Integer", description: "Parse numeric values as whole integers" },
  { id: "float_2", label: "To Decimal (2dp)", description: "Parse numeric values rounded to 2 decimals" },
  { id: "date_iso", label: "Date (YYYY-MM-DD)", description: "Normalize common date formats to ISO YYYY-MM-DD" },
];

function decimalParts(text) {
  const match = /^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:[eE]([+-]?\d+))?$/.exec(text);
  if (!match) return null;
  const integer = match[2] || "0";
  const fraction = match[3] ?? match[4] ?? "";
  const exponent = Number(match[5] || 0);
  if (!Number.isSafeInteger(exponent) || Math.abs(exponent) > 1000) return null;
  return {
    negative: match[1] === "-",
    digits: `${integer}${fraction}`.replace(/^0+(?=\d)/, ""),
    scale: fraction.length - exponent,
  };
}

function decimalIntegerText(text) {
  const parts = decimalParts(text);
  if (!parts) return null;
  const decimalPosition = parts.digits.length - parts.scale;
  const magnitude =
    decimalPosition <= 0
      ? "0"
      : decimalPosition >= parts.digits.length
        ? parts.digits + "0".repeat(decimalPosition - parts.digits.length)
        : parts.digits.slice(0, decimalPosition);
  const normalized = magnitude.replace(/^0+(?=\d)/, "");
  return parts.negative && normalized !== "0" ? `-${normalized}` : normalized;
}

function decimalTwoPlaces(text) {
  const parts = decimalParts(text);
  if (!parts) return null;
  const value = BigInt(parts.digits);
  const shift = 2 - parts.scale;
  let cents;
  if (shift >= 0) {
    cents = value * 10n ** BigInt(shift);
  } else {
    const divisor = 10n ** BigInt(-shift);
    const quotient = value / divisor;
    const remainder = value % divisor;
    cents = quotient + (remainder * 2n >= divisor ? 1n : 0n);
  }
  const sign = parts.negative && cents !== 0n ? "-" : "";
  const whole = cents / 100n;
  const fraction = String(cents % 100n).padStart(2, "0");
  return `${sign}${whole}.${fraction}`;
}

function isoDate(yearText, monthText, dayText) {
  const year = Number(yearText);
  const month = Number(monthText);
  const day = Number(dayText);
  if (
    !Number.isInteger(year) ||
    !Number.isInteger(month) ||
    !Number.isInteger(day) ||
    year < 1 ||
    year > 9999 ||
    month < 1 ||
    month > 12
  ) {
    return null;
  }
  const leapYear = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  const daysInMonth = [
    31,
    leapYear ? 29 : 28,
    31,
    30,
    31,
    30,
    31,
    31,
    30,
    31,
    30,
    31,
  ][month - 1];
  if (day < 1 || day > daysInMonth) return null;
  return `${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

function transformDateToIso(text) {
  const iso = /^(\d{4})-(\d{2})-(\d{2})(.*)$/.exec(text);
  if (iso) {
    const date = isoDate(iso[1], iso[2], iso[3]);
    if (!date) return null;
    if (!iso[4]) return date;
    const time = /^(?:T| )(\d{2}):(\d{2})(?::(\d{2})(?:[.,]\d{1,6})?)?(?:Z|[+-](\d{2})(?::?(\d{2}))?)?$/i.exec(
      iso[4]
    );
    if (!time) return null;
    if (
      Number(time[1]) > 23 ||
      Number(time[2]) > 59 ||
      Number(time[3] || 0) > 59 ||
      Number(time[4] || 0) > 23 ||
      Number(time[5] || 0) > 59
    ) {
      return null;
    }
    return date;
  }

  const numeric = /^(\d{1,2})[-/](\d{1,2})[-/](\d{4})$/.exec(text);
  if (numeric) {
    return (
      isoDate(numeric[3], numeric[2], numeric[1]) ||
      isoDate(numeric[3], numeric[1], numeric[2])
    );
  }

  const monthNames = {
    jan: "01",
    feb: "02",
    mar: "03",
    apr: "04",
    may: "05",
    jun: "06",
    jul: "07",
    aug: "08",
    sep: "09",
    oct: "10",
    nov: "11",
    dec: "12",
  };
  const named = /^(\d{1,2})[- ]([a-z]{3})[- ](\d{4})$/i.exec(text);
  if (named) {
    return isoDate(named[3], monthNames[named[2].toLowerCase()], named[1]);
  }
  return null;
}

export function applyColumnTransformation(value, transformationId) {
  if (!transformationId || transformationId === "none") return value;
  if (value === null || value === undefined) return value;

  const text = String(value);
  switch (transformationId) {
    case "trim":
      return text.trim();
    case "uppercase":
      return text.toUpperCase();
    case "lowercase":
      return text.toLowerCase();
    case "titlecase":
      return text.replace(/\S+/g, (word) =>
        word.charAt(0).toUpperCase() + word.slice(1).toLowerCase()
      );
    case "remove_spaces":
      return text.replace(/\s+/g, "");
    case "integer": {
      const cleaned = text.trim().replaceAll(",", "");
      if (!cleaned) return value;
      const integer = decimalIntegerText(cleaned);
      if (integer === null) return value;
      const parsed = Number(integer);
      return Number.isSafeInteger(parsed) ? parsed : integer;
    }
    case "float_2": {
      const cleaned = text.trim().replaceAll(",", "");
      if (!cleaned) return value;
      const rounded = decimalTwoPlaces(cleaned);
      if (rounded === null) return value;
      const parsed = Number(rounded);
      return Number.isFinite(parsed) ? parsed : value;
    }
    case "date_iso": {
      const trimmed = text.trim();
      if (!trimmed) return value;
      return transformDateToIso(trimmed) || value;
    }
    default:
      return value;
  }
}
