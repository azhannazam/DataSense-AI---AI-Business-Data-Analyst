/** Typed fetch wrapper. All requests are same-origin and carry the CSRF header. */
export interface ErrorDetail {
  code: string;
  detail: string;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly details: ErrorDetail[] = [],
  ) {
    super(message);
  }
}

export const BASE = "/api/v1";
export const HEADERS = { "X-Requested-With": "datasense" };

export async function toError(reply: Response): Promise<ApiError> {
  try {
    const { error } = (await reply.json()) as { error: { code: string; message: string; details?: ErrorDetail[] } };
    return new ApiError(reply.status, error.code, error.message, error.details);
  } catch {
    const message =
      reply.status === 413
        ? "The file is too large."
        : "The server did not answer properly. Check that the backend is running.";
    return new ApiError(reply.status, "UNREACHABLE", message);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let reply: Response;
  try {
    const form = body instanceof FormData;
    reply = await fetch(BASE + path, {
      method,
      headers: body && !form ? { ...HEADERS, "Content-Type": "application/json" } : HEADERS,
      body: form ? body : body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "UNREACHABLE", "Cannot reach the server. Check that the laptop is on and connected.");
  }
  if (!reply.ok) throw await toError(reply);
  return (reply.status === 204 ? undefined : await reply.json()) as T;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body),
  put: <T>(path: string, body?: unknown) => request<T>("PUT", path, body),
  patch: <T>(path: string, body?: unknown) => request<T>("PATCH", path, body),
  delete: <T = void>(path: string) => request<T>("DELETE", path),
};

/** Upload with progress, which fetch does not offer. */
export function uploadFile<T>(path: string, file: File, onProgress: (share: number) => void): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", BASE + path);
    xhr.setRequestHeader("X-Requested-With", HEADERS["X-Requested-With"]);
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onerror = () => reject(new ApiError(0, "UNREACHABLE", "The upload was interrupted. Try again."));
    xhr.onload = async () => {
      if (xhr.status < 300) resolve(JSON.parse(xhr.responseText) as T);
      else reject(await toError(new Response(xhr.responseText, { status: xhr.status })));
    };
    const form = new FormData();
    form.append("file", file);
    xhr.send(form);
  });
}
