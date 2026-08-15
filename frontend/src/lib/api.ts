/**
 * Typed API client for the FastAPI backend.
 *
 * - JSON API calls go directly to the backend via axios (Authorization header added automatically)
 * - Binary assets (stream, download, thumbnail) go through Next.js proxy routes
 *   so the auth token is forwarded server-side (browser can't set headers on <video>/<a>)
 */
import axios, { AxiosInstance } from "axios";
import type {
  AuthToken,
  User,
  Project,
  ProjectDetail,
  Clip,
  CaptionStyleOption,
  TranscriptData,
} from "@/types";

/**
 * Backend base URL for browser-originated requests.
 *
 * Server-side proxy routes use `BACKEND` from `@/lib/backend` instead, which can
 * point at a private network alias the browser can't reach.
 */
const PUBLIC_BACKEND_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

// ── Token helpers ─────────────────────────────────────────────────────────────

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("vc_token");
}

export function setToken(token: string) {
  if (typeof window === "undefined") return;
  localStorage.setItem("vc_token", token);
  // Also set as cookie so Next.js API routes (server-side proxies) can read it
  document.cookie = `vc_token=${token}; path=/; max-age=${60 * 60 * 24 * 7}; SameSite=Lax`;
}

export function clearToken() {
  if (typeof window === "undefined") return;
  localStorage.removeItem("vc_token");
  localStorage.removeItem("vc_user");
  document.cookie = "vc_token=; path=/; max-age=0";
}

// ── Axios client (JSON API) ───────────────────────────────────────────────────

function createClient(): AxiosInstance {
  const client = axios.create({ baseURL: `${PUBLIC_BACKEND_URL}/api` });

  client.interceptors.request.use((config) => {
    const token = getToken();
    if (token) {
      config.headers = config.headers || {};
      config.headers["Authorization"] = `Bearer ${token}`;
    }
    return config;
  });

  client.interceptors.response.use(
    (r) => r,
    (err) => {
      if (err.response?.status === 401 && typeof window !== "undefined") {
        clearToken();
        window.location.href = "/login";
      }
      return Promise.reject(err);
    }
  );

  return client;
}

export const apiClient = createClient();

// ── Auth ─────────────────────────────────────────────────────────────────────

export const authApi = {
  register: (email: string, password: string, full_name?: string) =>
    apiClient
      .post<AuthToken>("/auth/register", { email, password, full_name })
      .then((r) => r.data),

  login: (email: string, password: string) =>
    apiClient
      .post<AuthToken>("/auth/login", { email, password })
      .then((r) => r.data),

  me: () => apiClient.get<User>("/auth/me").then((r) => r.data),
};

// ── Projects ─────────────────────────────────────────────────────────────────

export const projectsApi = {
  list: (skip = 0, limit = 20) =>
    apiClient
      .get<Project[]>("/projects", { params: { skip, limit } })
      .then((r) => r.data),

  createFromUrl: (data: {
    source_url: string;
    clip_count?: number;
    min_clip_duration?: number;
    max_clip_duration?: number;
    clip_topic?: string;
  }) => apiClient.post<Project>("/projects/url", data).then((r) => r.data),

  createFromUpload: (
    file: File,
    options: {
      clip_count?: number;
      min_clip_duration?: number;
      max_clip_duration?: number;
      clip_topic?: string;
    },
    onProgress?: (pct: number) => void
  ) => {
    const form = new FormData();
    form.append("file", file);
    form.append("clip_count", String(options.clip_count ?? 5));
    form.append("min_clip_duration", String(options.min_clip_duration ?? 30));
    form.append("max_clip_duration", String(options.max_clip_duration ?? 90));
    if (options.clip_topic) form.append("clip_topic", options.clip_topic);

    return apiClient
      .post<Project>("/projects/upload", form, {
        headers: { "Content-Type": "multipart/form-data" },
        onUploadProgress: (ev) => {
          if (ev.total && onProgress) {
            onProgress(Math.round((ev.loaded / ev.total) * 100));
          }
        },
      })
      .then((r) => r.data);
  },

  get: (id: string) =>
    apiClient.get<ProjectDetail>(`/projects/${id}`).then((r) => r.data),

  /** Re-run the pipeline for a project that ended in `error`. */
  retry: (id: string) =>
    apiClient.post<Project>(`/projects/${id}/retry`).then((r) => r.data),

  delete: (id: string) => apiClient.delete(`/projects/${id}`),

  /**
   * Every rendered clip as one ZIP. A single navigation, because browsers
   * block a burst of synthetic <a> clicks after the first download.
   */
  downloadAllUrl: (projectId: string) =>
    `/api/projects/${projectId}/download-all`,
};

// ── Clips ─────────────────────────────────────────────────────────────────────

export const clipsApi = {
  get: (id: string) =>
    apiClient.get<Clip>(`/clips/${id}`).then((r) => r.data),

  update: (id: string, data: Partial<Clip>) =>
    apiClient.patch<Clip>(`/clips/${id}`, data).then((r) => r.data),

  /**
   * Re-run the render with the clip's current settings — the retry path after a
   * failure, where nothing has changed so `update` would be a no-op.
   */
  rerender: (id: string) =>
    apiClient.post<Clip>(`/clips/${id}/rerender`).then((r) => r.data),

  delete: (id: string) => apiClient.delete(`/clips/${id}`),

  /** Caption presets, so the editor never drifts from the renderer. */
  styles: () =>
    apiClient
      .get<{ styles: CaptionStyleOption[] }>("/clips/styles")
      .then((r) => r.data.styles),

  /**
   * These three use the Next.js proxy routes so the browser never needs
   * to send an Authorization header directly (impossible with <video> and <a>).
   */
  streamUrl: (clipId: string) => `/api/clips/${clipId}/stream`,
  downloadUrl: (clipId: string) => `/api/clips/${clipId}/download`,
  thumbnailUrl: (clipId: string) => `/api/clips/${clipId}/thumbnail`,
};

// ── Transcript ────────────────────────────────────────────────────────────────

export const transcriptApi = {
  get: (projectId: string) =>
    apiClient
      .get<TranscriptData>(`/transcript/${projectId}`)
      .then((r) => r.data),

  update: (projectId: string, segments: TranscriptData["segments"]) =>
    apiClient
      .put(`/transcript/${projectId}`, { segments })
      .then((r) => r.data),
};
