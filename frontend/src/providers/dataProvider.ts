import type { BaseRecord, DataProvider } from "@refinedev/core";
import { API_BASE_URL } from "../api/client";

const RESOURCE_MAP: Record<string, string> = {
  agents: "agents",
  tasks: "tasks",
  reports: "reports",
  sources: "sources",
  activity: "activity",
};

function resolvePath(resource: string): string {
  return RESOURCE_MAP[resource] ?? resource;
}

export const dataProvider: DataProvider = {
  getApiUrl: () => API_BASE_URL,

  getList: async ({ resource, pagination, filters }) => {
    const params = new URLSearchParams();
    const currentPage = pagination?.currentPage ?? 1;
    const pageSize = pagination?.pageSize ?? 25;
    params.set("page", String(currentPage));
    params.set("page_size", String(pageSize));

    if (filters) {
      for (const f of filters) {
        if ("field" in f && f.value !== undefined && f.value !== null && f.value !== "") {
          params.set(f.field, String(f.value));
        }
      }
    }

    const res = await fetch(`${API_BASE_URL}/${resolvePath(resource)}?${params.toString()}`);
    if (!res.ok) {
      throw new Error(`Failed to fetch ${resource} (${res.status})`);
    }
    const json = (await res.json()) as { items: BaseRecord[]; total: number };
    return {
      data: json.items as never[],
      total: json.total,
    };
  },

  getOne: async ({ resource, id }) => {
    const res = await fetch(`${API_BASE_URL}/${resolvePath(resource)}/${encodeURIComponent(String(id))}`);
    if (!res.ok) {
      throw new Error(`Failed to load ${resource}/${id} (${res.status})`);
    }
    const data = await res.json();
    return { data };
  },

  create: async ({ resource, variables }) => {
    const res = await fetch(`${API_BASE_URL}/${resolvePath(resource)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(variables),
    });
    if (!res.ok) {
      throw new Error(`Failed to create ${resource} (${res.status})`);
    }
    const data = await res.json();
    return { data };
  },

  update: async ({ resource, id, variables }) => {
    const res = await fetch(`${API_BASE_URL}/${resolvePath(resource)}/${encodeURIComponent(String(id))}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(variables),
    });
    if (!res.ok) {
      throw new Error(`Failed to update ${resource}/${id} (${res.status})`);
    }
    const data = await res.json();
    return { data };
  },

  deleteOne: async ({ resource, id }) => {
    const res = await fetch(`${API_BASE_URL}/${resolvePath(resource)}/${encodeURIComponent(String(id))}`, {
      method: "DELETE",
    });
    if (!res.ok) {
      throw new Error(`Failed to delete ${resource}/${id} (${res.status})`);
    }
    return { data: { id } as never };
  },
};
