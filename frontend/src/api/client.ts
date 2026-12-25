import type {
  AgentRecord,
  CheckpointStatus,
  CreateMemoryPayload,
  CreateTaskPayload,
  DashboardOverview,
  ExecutionEvent,
  MemoryRecord,
  ModelsStatus,
  ModelTestResult,
  PaginatedResponse,
  ReportDetail,
  ReportSummary,
  ResearchTaskDetail,
  ResearchTaskSummary,
  SettingsData,
  SourceRecord,
  UpdateMemoryPayload,
} from "../types/api";

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL?.replace(/\/+$/, "") || "/api/v1";

export class ApiError extends Error {
  status: number;
  errorCode: string;
  details: Record<string, unknown>;

  constructor(
    message: string,
    status: number,
    errorCode = "api_error",
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.errorCode = errorCode;
    this.details = details;
  }
}

function buildQuery(params: Record<string, string | number | undefined | null>): string {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") {
      sp.set(key, String(value));
    }
  });
  const s = sp.toString();
  return s ? `?${s}` : "";
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...(init?.headers ?? {}),
    },
  });

  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    let errorCode = "http_error";
    let details: Record<string, unknown> = {};
    try {
      const body = (await response.json()) as {
        message?: string;
        error_code?: string;
        details?: Record<string, unknown>;
      };
      if (body.message) message = body.message;
      if (body.error_code) errorCode = body.error_code;
      if (body.details) details = body.details;
    } catch {
      // ignore non-JSON error body
    }
    throw new ApiError(message, response.status, errorCode, details);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export const api = {
  getOverview: () => request<DashboardOverview>("/dashboard/overview"),

  listAgents: () => request<PaginatedResponse<AgentRecord>>("/agents"),
  getAgent: (id: string) => request<AgentRecord>(`/agents/${encodeURIComponent(id)}`),
  updateAgent: (id: string, body: Partial<Pick<AgentRecord, "enabled" | "default_model" | "description">>) =>
    request<AgentRecord>(`/agents/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  listAgentTasks: (id: string, page = 1, pageSize = 10) =>
    request<PaginatedResponse<ResearchTaskSummary>>(
      `/agents/${encodeURIComponent(id)}/tasks${buildQuery({ page, page_size: pageSize })}`,
    ),

  listTasks: (params: { status?: string; search?: string; page?: number; page_size?: number } = {}) =>
    request<PaginatedResponse<ResearchTaskSummary>>(`/tasks${buildQuery(params)}`),
  getTask: (id: string) => request<ResearchTaskDetail>(`/tasks/${encodeURIComponent(id)}`),
  createTask: (payload: CreateTaskPayload) =>
    request<ResearchTaskSummary>("/tasks", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  submitResearch: (payload: CreateTaskPayload) =>
    request<ResearchTaskSummary>("/research/submit", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  startTask: (id: string) =>
    request<ResearchTaskSummary>(`/tasks/${encodeURIComponent(id)}/start`, { method: "POST" }),
  retryTask: (id: string) =>
    request<ResearchTaskSummary>(`/tasks/${encodeURIComponent(id)}/retry`, { method: "POST" }),
  cancelTask: (id: string) =>
    request<ResearchTaskSummary>(`/tasks/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
  getTaskCheckpoint: (id: string) =>
    request<CheckpointStatus>(`/tasks/${encodeURIComponent(id)}/checkpoint`),
  resumeTask: (id: string) =>
    request<ResearchTaskSummary>(`/tasks/${encodeURIComponent(id)}/resume`, { method: "POST" }),
  deleteTask: (id: string) =>
    request<void>(`/tasks/${encodeURIComponent(id)}`, { method: "DELETE" }),

  listMemories: (
    params: {
      category?: string;
      status?: string;
      task_id?: string;
      search?: string;
      sort_by?: string;
      sort_order?: string;
      page?: number;
      page_size?: number;
    } = {},
  ) => request<PaginatedResponse<MemoryRecord>>(`/memories${buildQuery(params)}`),
  getMemory: (id: string) => request<MemoryRecord>(`/memories/${encodeURIComponent(id)}`),
  createMemory: (payload: CreateMemoryPayload) =>
    request<MemoryRecord>("/memories", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateMemory: (id: string, payload: UpdateMemoryPayload) =>
    request<MemoryRecord>(`/memories/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  archiveMemory: (id: string) =>
    request<MemoryRecord>(`/memories/${encodeURIComponent(id)}/archive`, { method: "POST" }),
  restoreMemory: (id: string) =>
    request<MemoryRecord>(`/memories/${encodeURIComponent(id)}/restore`, { method: "POST" }),
  deleteMemory: (id: string) =>
    request<void>(`/memories/${encodeURIComponent(id)}`, { method: "DELETE" }),

  listReports: (
    params: { task_id?: string; confidence_level?: string; search?: string; page?: number; page_size?: number } = {},
  ) => request<PaginatedResponse<ReportSummary>>(`/reports${buildQuery(params)}`),
  getReport: (id: string) => request<ReportDetail>(`/reports/${encodeURIComponent(id)}`),
  getReportExportUrl: (id: string, format: "markdown" | "html" | "json" | "docx") =>
    `${API_BASE_URL}/reports/${encodeURIComponent(id)}/export/${format}`,
  downloadReportDocx: async (id: string): Promise<{ filename: string; blob: Blob }> => {
    const response = await fetch(
      `${API_BASE_URL}/reports/${encodeURIComponent(id)}/export/docx`,
      {
        method: "GET",
        headers: {
          Accept: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        },
      },
    );
    if (!response.ok) {
      let message = `Failed to export Word document (${response.status})`;
      try {
        const body = (await response.json()) as { message?: string };
        if (body.message) message = body.message;
      } catch {
        // ignore non-JSON error body
      }
      throw new ApiError(message, response.status, "docx_export_error");
    }
    const disposition = response.headers.get("Content-Disposition") ?? "";
    const match = disposition.match(/filename="([^"]+)"/i);
    const rawName = match?.[1] ?? `research-report-${id.slice(0, 8)}.docx`;
    const safeName = rawName.replace(/[^A-Za-z0-9._-]/g, "-") || "research-report.docx";
    const filename = safeName.toLowerCase().endsWith(".docx") ? safeName : `${safeName}.docx`;
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    try {
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
    } finally {
      URL.revokeObjectURL(url);
    }
    return { filename, blob };
  },

  listSources: (
    params: { task_id?: string; domain?: string; status?: string; search?: string; page?: number; page_size?: number } = {},
  ) => request<PaginatedResponse<SourceRecord>>(`/sources${buildQuery(params)}`),

  listActivity: (
    params: {
      task_id?: string;
      agent_id?: string;
      event_type?: string;
      severity?: string;
      since?: string;
      until?: string;
      page?: number;
      page_size?: number;
    } = {},
  ) => request<PaginatedResponse<ExecutionEvent>>(`/activity${buildQuery(params)}`),

  getModels: () => request<ModelsStatus>("/models"),
  selectModel: (model_name: string) =>
    request<ModelsStatus>("/models/select", {
      method: "POST",
      body: JSON.stringify({ model_name }),
    }),
  testOllamaConnection: () =>
    request<{ connected: boolean; base_url: string; latency_ms: number | null; message: string | null }>(
      "/models/test-connection",
      { method: "POST" },
    ),
  testModelInference: (body: { model_name?: string; prompt: string }) =>
    request<ModelTestResult>("/models/test-inference", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  getSettings: () => request<SettingsData>("/settings"),
  updateSettings: (body: Partial<SettingsData>) =>
    request<SettingsData>("/settings", {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
};
