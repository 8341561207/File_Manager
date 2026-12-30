export const API_BASE =
  import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") ?? "http://127.0.0.1:8000";

export async function apiRequest(path, { token, ...options } = {}) {
  const headers = new Headers(options.headers || {});
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (response.status === 204) return null;

  const contentType = response.headers.get("content-type") || "";
  const body = contentType.includes("application/json")
    ? await response.json()
    : await response.text();

  if (!response.ok) {
    const rawDetail = typeof body === "object" && body !== null ? body.detail : body;
    let message = `Request failed (${response.status})`;
    let diagnostics = null;

    if (typeof rawDetail === "string" && rawDetail.trim()) {
      message = rawDetail;
    } else if (rawDetail && typeof rawDetail === "object") {
      message = rawDetail.message || JSON.stringify(rawDetail);
      diagnostics = rawDetail.diagnostics || null;
    }

    const error = new Error(message);
    error.status = response.status;
    error.diagnostics = diagnostics;
    throw error;
  }

  return body;
}

export async function downloadProtectedFile(path, filename, token) {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!response.ok) {
    throw new Error(`Download failed (${response.status})`);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}
