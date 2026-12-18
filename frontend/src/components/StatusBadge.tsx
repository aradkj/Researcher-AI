import { Tag } from "antd";

export function StatusTag({ status }: { status: string }) {
  const s = (status || "").toLowerCase();
  const colorMap: Record<string, string> = {
    healthy: "success",
    completed: "success",
    fetched: "success",
    idle: "default",
    high: "success",
    running: "processing",
    collected: "processing",
    medium: "warning",
    degraded: "warning",
    warning: "warning",
    pending: "gold",
    queued: "gold",
    low: "orange",
    insufficient: "volcano",
    unconfigured: "default",
    cancelled: "default",
    failed: "error",
    unhealthy: "error",
    error: "error",
    blocked: "red",
    fetch_failed: "volcano",
  };
  return <Tag color={colorMap[s] ?? "default"}>{status.toUpperCase()}</Tag>;
}

export function formatBytes(bytes: number | null | undefined): string {
  if (!bytes || bytes <= 0) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let idx = 0;
  let value = bytes;
  while (value >= 1024 && idx < units.length - 1) {
    value /= 1024;
    idx += 1;
  }
  return `${value.toFixed(idx === 0 ? 0 : 2)} ${units[idx]}`;
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString();
}
