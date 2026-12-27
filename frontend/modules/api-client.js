export class ApiError extends Error {
  constructor(message, status = 0, payload = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
  }
}

function responseDetail(payload) {
  const detail = payload && typeof payload === "object"
    ? (payload.detail ?? payload.message)
    : null;
  if (typeof detail === "string") return detail.trim().slice(0, 280);
  if (Array.isArray(detail)) {
    return detail.map((item) => {
      if (!item || typeof item !== "object") return "";
      const message = typeof item.msg === "string" ? item.msg : "";
      const location = Array.isArray(item.loc)
        ? item.loc.filter((part) => typeof part === "string" || typeof part === "number").join(" → ")
        : "";
      return [location, message].filter(Boolean).join(": ");
    }).filter(Boolean).join(" · ").slice(0, 280);
  }
  return "";
}

function describeHttpError(status, payload) {
  if (status === 401) return "Your session is invalid or has expired. Sign in again.";
  if (status === 403) return "This account is not permitted to access this operation.";
  if (status === 404) return responseDetail(payload) || "The requested case or API route was not found.";
  if (status === 413) return responseDetail(payload) || "The selected file exceeds the backend upload limit.";
  if (status === 422) return responseDetail(payload) || "The backend could not validate the submitted information.";
  if (status >= 500) {
    const requestId = typeof payload?.request_id === "string" ? payload.request_id : "";
    return requestId
      ? `The DeepGuard service encountered an error. Share request ID ${requestId} with the administrator.`
      : "The DeepGuard service encountered an error. Try again shortly.";
  }
  return responseDetail(payload) || `The request could not be completed (HTTP ${status}).`;
}

export function createApiClient({ apiUrl, getToken, onUnauthorized }) {
  async function apiJSON(url, options = {}, { authenticated = true, invalidateOnAuth = true } = {}) {
    const headers = new Headers(options.headers || {});
    headers.set("Accept", "application/json");
    const token = authenticated ? getToken() : "";
    if (token) headers.set("Authorization", `Bearer ${token}`);

    let response;
    try {
      response = await fetch(url, { ...options, headers, credentials: "omit" });
    } catch {
      throw new ApiError(`Could not reach the DeepGuard API at ${apiUrl}. Confirm that FastAPI is running.`);
    }

    const body = await response.text().catch(() => "");
    let payload = null;
    if (body) {
      try { payload = JSON.parse(body); } catch { payload = null; }
    }
    if (!response.ok) {
      const error = new ApiError(describeHttpError(response.status, payload), response.status, payload);
      if (authenticated && invalidateOnAuth && (response.status === 401 || response.status === 403)) onUnauthorized();
      throw error;
    }
    if (body && payload === null) throw new ApiError("The API returned malformed JSON.", response.status);
    return payload;
  }

  async function downloadProtectedFile(url, filename) {
    const headers = new Headers({ Accept: "application/octet-stream, application/pdf, application/json" });
    const token = getToken();
    if (token) headers.set("Authorization", `Bearer ${token}`);
    let response;
    try {
      response = await fetch(url, { headers, credentials: "omit" });
    } catch {
      throw new ApiError(`Could not reach the DeepGuard API at ${apiUrl}.`);
    }
    if (!response.ok) {
      let payload = null;
      try { payload = await response.json(); } catch { payload = null; }
      const error = new ApiError(describeHttpError(response.status, payload), response.status, payload);
      if (response.status === 401 || response.status === 403) onUnauthorized();
      throw error;
    }
    const objectURL = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = objectURL;
    link.download = filename;
    link.hidden = true;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(objectURL), 30_000);
  }

  return { apiJSON, downloadProtectedFile };
}
