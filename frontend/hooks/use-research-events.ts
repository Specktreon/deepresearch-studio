"use client";

import { useEffect, useRef, useState } from "react";

import { api } from "@/lib/api";
import type { ResearchEvent } from "@/types";

type ConnState = "idle" | "connecting" | "open" | "closed" | "error";

/**
 * Subscribes to the backend's Server-Sent Events stream for one project.
 * Loads history first, then streams new events (resuming from the last seen id on reconnect).
 */
export function useResearchEvents(projectId: string, opts: { live: boolean; onEvent?: (e: ResearchEvent) => void }) {
  // Events are tagged with the project they belong to, so switching projects never shows stale rows.
  const [store, setStore] = useState<{ pid: string; events: ResearchEvent[] }>({ pid: projectId, events: [] });
  const [conn, setConn] = useState<ConnState>("idle");
  const lastId = useRef(0);
  const onEventRef = useRef(opts.onEvent);
  useEffect(() => {
    onEventRef.current = opts.onEvent;
  });
  const events = store.pid === projectId ? store.events : [];
  const add = (pid: string, rows: ResearchEvent[]) =>
    setStore((prev) => ({ pid, events: mergeEvents(prev.pid === pid ? prev.events : [], rows) }));

  // History (always).
  useEffect(() => {
    let cancelled = false;
    lastId.current = 0;
    api
      .getEventHistory(projectId)
      .then((rows) => {
        if (cancelled) return;
        add(projectId, rows);
        if (rows.length) lastId.current = Math.max(lastId.current, rows[rows.length - 1].id);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  // Live stream while the project is active.
  useEffect(() => {
    if (!opts.live) return;
    let es: EventSource | null = null;
    let retry: ReturnType<typeof setTimeout> | null = null;
    let closed = false;

    const connect = () => {
      setConn("connecting");
      es = new EventSource(api.eventsUrl(projectId, lastId.current));
      es.onopen = () => setConn("open");
      es.addEventListener("research", (msg) => {
        const evt = JSON.parse((msg as MessageEvent).data) as ResearchEvent;
        if (evt.id <= lastId.current) return;
        lastId.current = evt.id;
        add(projectId, [evt]);
        onEventRef.current?.(evt);
      });
      es.addEventListener("end", () => {
        closed = true;
        es?.close();
        setConn("closed");
      });
      es.onerror = () => {
        es?.close();
        if (closed) return;
        setConn("error");
        retry = setTimeout(connect, 3000);
      };
    };
    connect();
    return () => {
      closed = true;
      if (retry) clearTimeout(retry);
      es?.close();
    };
  }, [projectId, opts.live]);

  return { events, state: opts.live ? conn : ("closed" as ConnState) };
}

function mergeEvents(prev: ResearchEvent[], incoming: ResearchEvent[]): ResearchEvent[] {
  if (!incoming.length) return prev;
  const seen = new Set(prev.map((e) => e.id));
  const merged = prev.concat(incoming.filter((e) => !seen.has(e.id)));
  merged.sort((a, b) => a.id - b.id);
  return merged;
}
