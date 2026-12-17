"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Camera, RefreshCw } from "lucide-react";

export interface LiveFrame {
  name: string;
  run_id: string;
  path?: string;
  url?: string;
  ts_ms?: number;
  ts?: number;
  bytes?: number;
  label?: string;
}

interface LiveFrameEvent {
  kind?: string;
  run_id?: string | null;
  payload?: Partial<LiveFrame> & { ts_ms?: number };
}

function frameUrl(frame: LiveFrame): string {
  if (frame.url) return frame.url;
  return `/api/live/frame/${encodeURIComponent(frame.run_id)}/${encodeURIComponent(frame.name)}`;
}

export default function LiveView({ runId }: { runId?: string | null }) {
  const [frames, setFrames] = useState<LiveFrame[]>([]);
  const [selected, setSelected] = useState<LiveFrame | null>(null);
  const [status, setStatus] = useState<{ running?: boolean; has_client?: boolean } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [refreshTick, setRefreshTick] = useState(0);

  const loadFrames = useCallback(async () => {
    if (!runId) {
      setFrames([]);
      setSelected(null);
      setStatus(null);
      return;
    }
    try {
      const res = await fetch(`/api/live/frames?run_id=${encodeURIComponent(runId)}`);
      if (!res.ok) throw new Error(await res.text());
      const data = (await res.json()) as { frames?: LiveFrame[] };
      const list = data.frames ?? [];
      setFrames(list);
      setSelected((prev) => prev ?? list[list.length - 1] ?? null);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [runId]);

  const loadStatus = useCallback(async () => {
    if (!runId) return;
    try {
      const res = await fetch(`/api/live/status?run_id=${encodeURIComponent(runId)}`);
      if (res.ok) setStatus((await res.json()) as { running?: boolean; has_client?: boolean });
    } catch {
      // status is best-effort; frame list above surfaces real errors
    }
  }, [runId]);

  useEffect(() => {
    void loadFrames();
    void loadStatus();
  }, [loadFrames, loadStatus, refreshTick]);

  useEffect(() => {
    if (!runId) return;
    const es = new EventSource("/api/events/stream?after=0");
    es.onmessage = (e) => {
      try {
        const ev = JSON.parse(e.data) as LiveFrameEvent;
        if (ev.kind !== "live.frame") return;
        const payloadRunId = ev.payload?.run_id ?? ev.run_id ?? undefined;
        if (payloadRunId && payloadRunId !== runId) return;
        void loadFrames();
        void loadStatus();
      } catch {
        // ignore stream parse error
      }
    };
    return () => es.close();
  }, [runId, loadFrames, loadStatus]);

  const captureNow = async () => {
    if (!runId) return;
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/actions/live-capture", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ run_id: runId, label: "studio" }),
      });
      if (!res.ok) {
        let msg = await res.text();
        try {
          msg = (JSON.parse(msg) as { error?: string }).error ?? msg;
        } catch {
          // keep raw text
        }
        throw new Error(msg);
      }
      await loadFrames();
      await loadStatus();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  if (!runId) {
    return (
      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-plane)] p-6 py-8 text-center">
        <p className="text-sm font-medium text-[var(--fg-primary)]">Canlı görüntü için bir koşu seçin.</p>
        <p className="mt-1 text-xs text-[var(--fg-secondary)]">
          Sol taraftan bir koşu seçtikten sonra burada canlı kareler görünecek.
        </p>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-[var(--fg-primary)]">Canlı İzleme</h2>
          <p className="tabular mt-0.5 text-xs text-[var(--fg-secondary)]">
            {runId} · {frames.length} kare ·{" "}
            {status?.running ? "poller çalışıyor" : status?.has_client ? "istemci bağlı" : "canlı istemci yok"}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => setRefreshTick((t) => t + 1)}
            className="inline-flex h-9 items-center gap-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-control)] px-3 text-xs font-medium text-[var(--fg-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--fg-primary)]"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Yenile
          </button>
          <button
            disabled={busy}
            onClick={() => void captureNow()}
            className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-[var(--accent-ember)] px-3.5 text-xs font-semibold text-white shadow-[0_4px_12px_rgba(234,88,12,0.3)] transition hover:bg-[var(--accent-ember-bright)] disabled:opacity-50"
          >
            <Camera className="h-4 w-4" /> {busy ? "Alınıyor..." : "Screenshot al"}
          </button>
        </div>
      </div>

      {error && (
        <p className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-300">{error}</p>
      )}

      {selected ? (
        <div className="overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-black">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={frameUrl(selected)} alt={selected.name} className="max-h-[60vh] w-full object-contain" />
          <p className="tabular border-t border-[var(--border-subtle)] bg-[var(--bg-plane)] px-4 py-2 text-[11px] text-[var(--fg-secondary)]">
            {selected.name}
            {selected.ts_ms != null ? ` · ${new Date(selected.ts_ms).toLocaleTimeString()}` : ""}
            {selected.bytes != null ? ` · ${selected.bytes} B` : ""}
          </p>
        </div>
      ) : (
        <p className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-plane)] px-6 py-10 text-center text-xs text-[var(--fg-secondary)]">
          Henüz canlı kare yok. Canlı bir istemci başlatın ya da &quot;Screenshot al&quot; düğmesini deneyin.
        </p>
      )}

      {frames.length > 0 && (
        <div className="grid grid-cols-3 gap-3 sm:grid-cols-4 lg:grid-cols-6">
          {[...frames].reverse().map((frame) => (
            <button
              key={frame.name}
              onClick={() => setSelected(frame)}
              className={`overflow-hidden rounded-xl border text-left transition ${
                selected?.name === frame.name
                  ? "border-orange-500/60"
                  : "border-[var(--border-subtle)] hover:border-orange-500/40"
              }`}
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={frameUrl(frame)} alt={frame.name} className="aspect-video w-full object-cover" loading="lazy" />
              <span className="tabular block truncate bg-[var(--bg-plane)] px-2 py-1 text-[10px] text-[var(--fg-muted)]">
                {frame.ts_ms != null ? new Date(frame.ts_ms).toLocaleTimeString() : frame.name}
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
