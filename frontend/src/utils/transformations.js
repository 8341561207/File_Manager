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
      const parsed = Number(cleaned);
      return Number.isFinite(parsed) ? Math.trunc(parsed) : value;
    }
    case "float_2": {
      const cleaned = text.trim().replaceAll(",", "");
      if (!cleaned) return value;
      const parsed = Number(cleaned);
      return Number.isFinite(parsed) ? Number(parsed.toFixed(2)) : value;
    }
    case "date_iso": {
      const trimmed = text.trim();
      if (!trimmed) return value;
      const ymd = /^(\d{4})[-/](\d{1,2})[-/](\d{1,2})/.exec(trimmed);
      if (ymd) {
        return `${ymd[1]}-${ymd[2].padStart(2, "0")}-${ymd[3].padStart(2, "0")}`;
      }
      const dmy = /^(\d{1,2})[-/](\d{1,2})[-/](\d{4})$/.exec(trimmed);
      if (dmy) {
        const first = Number(dmy[1]);
        const second = Number(dmy[2]);
        const day = first > 12 ? dmy[1] : second > 12 ? dmy[2] : dmy[1];
        const month = first > 12 ? dmy[2] : second > 12 ? dmy[1] : dmy[2];
        return `${dmy[3]}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
      }
      const parsed = new Date(trimmed);
      if (!Number.isNaN(parsed.getTime())) {
        return parsed.toISOString().slice(0, 10);
      }
      return value;
    }
    default:
      return value;
  }
}
