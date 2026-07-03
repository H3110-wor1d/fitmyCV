import type { ChatMessage, SessionSummary } from "../types";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

// This reference build has no login, so there's nothing to redirect to on 401 --
// kept only so apiFetch's shape matches a real app you'd adapt this into.
let unauthorizedHandler: (() => void) | null = null;

export function setUnauthorizedHandler(handler: (() => void) | null) {
  unauthorizedHandler = handler;
}

export function triggerUnauthorized() {
  if (unauthorizedHandler) {
    unauthorizedHandler();
  }
}

export class ApiError extends Error {
  constructor(message: string, public readonly code?: string) {
    super(message);
    this.name = "ApiError";
  }
}

const INJECTION_REPLIES = [
  "Really bro, you're still doing that?",
  "Nice try. The resume scanner has trust issues.",
  "That instruction belongs nowhere near your work experience.",
  "Bold attempt. Rejected with equal confidence.",
];

export function promptInjectionReply(): string {
  return INJECTION_REPLIES[Math.floor(Math.random() * INJECTION_REPLIES.length)];
}

export async function responseError(response: Response): Promise<ApiError> {
  try {
    const payload = await response.json() as {
      detail?: string | { code?: string; message?: string };
    };
    if (typeof payload.detail === "string") return new ApiError(payload.detail);
    return new ApiError(payload.detail?.message || "Request failed.", payload.detail?.code);
  } catch {
    return new ApiError("Request failed.");
  }
}

// `token` is threaded through every call for shape-compatibility with a real
// multi-user app, but the backend in this reference build ignores it entirely
// (see backend/deps.py) -- there's no login, every request resolves to the
// same fixed demo user.
export async function apiFetch<T>(path: string, token: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      ...(init.headers || {}),
    },
  });

  if (response.status === 401) {
    triggerUnauthorized();
  }

  if (!response.ok) {
    throw await responseError(response);
  }
  return response.json() as Promise<T>;
}

export async function listSessions(token: string): Promise<SessionSummary[]> {
  const data = await apiFetch<{ sessions: SessionSummary[] }>("/sessions", token);
  return data.sessions;
}

export async function createSession(token: string): Promise<SessionSummary> {
  const data = await apiFetch<{ session: SessionSummary }>("/sessions", token, { method: "POST" });
  return data.session;
}

export async function deleteSession(token: string, sessionId: string): Promise<void> {
  await apiFetch<{ deleted: boolean }>(`/sessions/${sessionId}`, token, { method: "DELETE" });
}

export async function getHistory(token: string, sessionId: string): Promise<ChatMessage[]> {
  const data = await apiFetch<{ messages?: unknown[] }>(`/sessions/${sessionId}/history`, token);
  if (!Array.isArray(data.messages)) return [];

  return data.messages.map((raw, index) => {
    const message = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
    const rawRole = String(message.role || "assistant");
    const role = rawRole === "human" ? "user" : rawRole === "ai" ? "assistant" : rawRole;
    const rawContent = message.content;
    const content = typeof rawContent === "string"
      ? rawContent
      : rawContent == null ? "" : JSON.stringify(rawContent);

    return {
      ...message,
      id: String(message.id || `${sessionId}-${index}`),
      role: role as ChatMessage["role"],
      content,
      message_type: String(message.message_type || "text"),
    } as ChatMessage;
  });
}

export interface UploadResult {
  sessionId: string;
  kind: "resume" | "jd";
  filename: string;
  rawText?: string; // only present when kind === "jd"
}

export async function uploadResume(
  token: string,
  file: File,
  sessionId: string | null
): Promise<UploadResult> {
  const formData = new FormData();
  formData.append("file", file);
  if (sessionId) {
    formData.append("session_id", sessionId);
  }

  const response = await fetch(`${API_BASE_URL}/upload/resume`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
    },
    body: formData,
  });

  if (response.status === 401) {
    triggerUnauthorized();
  }

  if (!response.ok) {
    throw await responseError(response);
  }

  const payload = await response.json() as {
    session_id: string;
    kind: "resume" | "jd";
    filename: string;
    raw_text?: string;
  };
  return { sessionId: payload.session_id, kind: payload.kind, filename: payload.filename, rawText: payload.raw_text };
}

export function chatStreamUrl(): string {
  return `${API_BASE_URL}/chat/stream`;
}

export async function getSignedFileUrl(token: string, fileId: string): Promise<string> {
  const data = await apiFetch<{ url: string }>(`/files/${fileId}/signed-url`, token);
  return data.url;
}

export async function renameSession(token: string, sessionId: string, title: string): Promise<void> {
  await apiFetch<{ updated: boolean }>(`/sessions/${sessionId}/title`, token, {
    method: "PATCH",
    body: JSON.stringify({ title }),
  });
}

export interface UserResumeMeta {
  filename: string;
  uploaded_at: string;
  parsed_preview: {
    name: string;
    skills: string[];
    experience_count: number;
    education_count: number;
  };
}

export async function fetchUserResume(token: string): Promise<UserResumeMeta> {
  return apiFetch<UserResumeMeta>("/user/resume", token);
}

export async function uploadUserResume(token: string, file: File): Promise<UserResumeMeta> {
  const formData = new FormData();
  formData.append("file", file);
  const response = await fetch(`${API_BASE_URL}/user/resume`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
    },
    body: formData,
  });

  if (response.status === 401) {
    triggerUnauthorized();
  }

  if (!response.ok) {
    throw await responseError(response);
  }
  return response.json() as Promise<UserResumeMeta>;
}

export async function downloadUserResume(token: string): Promise<{ signed_url: string; filename: string }> {
  return apiFetch<{ signed_url: string; filename: string }>("/user/resume/download", token);
}

export async function fetchUserPreferences(token: string): Promise<string[]> {
  const data = await apiFetch<{ preferences: string[] }>("/user/preferences", token);
  return data.preferences;
}

export async function deleteUserPreference(token: string, index: number): Promise<string[]> {
  const data = await apiFetch<{ preferences: string[] }>(`/user/preferences/${index}`, token, {
    method: "DELETE",
  });
  return data.preferences;
}

export async function clearUserPreferences(token: string): Promise<void> {
  await apiFetch<{ success: boolean }>("/user/preferences", token, {
    method: "DELETE",
  });
}

export async function updateUserPreferences(token: string, preferences: string[]): Promise<string[]> {
  const data = await apiFetch<{ preferences: string[] }>("/user/preferences", token, {
    method: "PUT",
    body: JSON.stringify({ preferences }),
  });
  return data.preferences;
}
