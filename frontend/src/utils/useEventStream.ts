import { useEffect, useRef, useState } from "react";
import { API_BASE_URL } from "../api/client";
import type { ExecutionEvent } from "../types/api";

interface UseEventStreamOptions {
  taskId?: string | null;
  enabled?: boolean;
  onEvent?: (event: ExecutionEvent) => void;
  onReplayGap?: (reason: string) => void;
}

const STREAM_EVENT_TYPES = [
  "task_started",
  "stage_progress",
  "task_completed",
  "task_failed",
  "task_cancelled",
];

export function useEventStream({ taskId, enabled = true, onEvent, onReplayGap }: UseEventStreamOptions) {
  const [connected, setConnected] = useState(false);
  const [lastError, setLastError] = useState<string | null>(null);
  const [replayGap, setReplayGap] = useState<string | null>(null);
  const callbackRef = useRef(onEvent);
  const gapRef = useRef(onReplayGap);
  const lastEventIdRef = useRef<string | null>(null);
  callbackRef.current = onEvent;
  gapRef.current = onReplayGap;

  useEffect(() => {
    lastEventIdRef.current = null;
    setReplayGap(null);
  }, [taskId]);

  useEffect(() => {
    if (!enabled || typeof EventSource === "undefined") {
      setConnected(false);
      return;
    }

    let source: EventSource | null = null;
    let reconnectTimer: number | null = null;
    let cancelled = false;

    const connect = () => {
      if (cancelled) return;
      const basePath = taskId
        ? `${API_BASE_URL}/tasks/${encodeURIComponent(taskId)}/events`
        : `${API_BASE_URL}/activity/stream`;
      const url = lastEventIdRef.current
        ? `${basePath}?last_event_id=${encodeURIComponent(lastEventIdRef.current)}`
        : basePath;

      source = new EventSource(url);

      source.addEventListener("connected", () => {
        setConnected(true);
        setLastError(null);
      });

      source.addEventListener("replay_gap", (ev: Event) => {
        try {
          const parsed = JSON.parse((ev as MessageEvent<string>).data) as { reason?: string };
          const reason = parsed.reason || "Event replay history unavailable.";
          setReplayGap(reason);
          gapRef.current?.(reason);
        } catch {
          setReplayGap("Event replay history unavailable.");
        }
      });

      const handleData = (ev: MessageEvent<string>) => {
        if (ev.lastEventId) {
          lastEventIdRef.current = ev.lastEventId;
        }
        try {
          const parsed = JSON.parse(ev.data) as ExecutionEvent;
          if (!ev.lastEventId && parsed.id) {
            lastEventIdRef.current = parsed.id;
          }
          callbackRef.current?.(parsed);
        } catch {
          // ignore malformed payload
        }
      };

      for (const evtType of STREAM_EVENT_TYPES) {
        source.addEventListener(evtType, handleData as EventListener);
      }
      source.onmessage = handleData;

      source.onerror = () => {
        setConnected(false);
        setLastError("SSE connection interrupted — reconnecting...");
        source?.close();
        if (!cancelled) {
          reconnectTimer = window.setTimeout(connect, 3000);
        }
      };
    };

    connect();

    return () => {
      cancelled = true;
      setConnected(false);
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
      source?.close();
    };
  }, [taskId, enabled]);

  return { connected, lastError, replayGap };
}
