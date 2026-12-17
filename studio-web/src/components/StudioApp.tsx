"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  Box,
  Camera,
  CheckCircle2,
  Layers,
  Package,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
} from "lucide-react";
import LiveView from "@/components/LiveView";
import Viewport3D, { stripMcCodes } from "@/components/Viewport3D";
import { studioApi } from "@/lib/api";
import type { InventoryItem, Overview, Part3D, RunDetail, Scene3DDetail } from "@/lib/types";

type TabId = "3d" | "runs" | "gui" | "spark" | "audit" | "live";
type RailMode = "scenes" | "runs";

export default function StudioApp() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [selectedScene, setSelectedScene] = useState<Scene3DDetail | null>(null);
  const [selectedRun, setSelectedRun] = useState<RunDetail | null>(null);
  const [selectedPart, setSelectedPart] = useState<Part3D | null>(null);
  const [selectedSlotItem, setSelectedSlotItem] = useState<InventoryItem | null>(null);
  const [tab, setTab] = useState<TabId>("3d");
  const [railMode, setRailMode] = useState<RailMode>("scenes");
  const [query, setQuery] = useState("");
  const [auditFilter, setAuditFilter] = useState<string>("all");
  const [sseLive, setSseLive] = useState(false);
  const [frameIndex, setFrameIndex] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [showRawJson, setShowRawJson] = useState(false);
  const [showComposer, setShowComposer] = useState(false);
  const [spawnInput, setSpawnInput] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const searchRef = useRef<HTMLInputElement | null>(null);
  const initializedRef = useRef(false);

  const loadOverview = useCallback(async () => {
    const ov = await studioApi.overview();
    setOverview(ov);
    if (!initializedRef.current) {
      initializedRef.current = true;
      if (ov.scenes3d.length > 0) {
        const anim = ov.scenes3d.find((s) => (s.frame_count ?? 1) > 1) ?? ov.scenes3d[0];
        const detail = await studioApi.scene(anim.id);
        setSelectedScene(detail);
        setFrameIndex(0);
        setPlaying((detail.frames?.length ?? 0) > 1);
      }
      if (ov.runs.length > 0) {
        const preferredRun =
          ov.runs.find((r) => r.id.includes("ensstone-live")) ?? ov.runs[0];
        const detail = await studioApi.run(preferredRun.id);
        setSelectedRun(detail);
      }
    }
    return ov;
  }, []);

  useEffect(() => {
    let es: EventSource | null = null;
    let debounceTimer: number | null = null;

    void loadOverview().then((ov) => {
      const lastSeq = (ov.recent_events ?? []).reduce((m, e) => Math.max(m, e.seq || 0), 0);
      es = new EventSource(`/api/events/stream?after=${lastSeq}`);
      es.onopen = () => setSseLive(true);
      es.onerror = () => setSseLive(false);
      es.onmessage = (e) => {
        try {
          const ev = JSON.parse(e.data) as { kind?: string };
          if (ev.kind === "run.saved" || ev.kind === "scene3d.saved") {
            if (debounceTimer) window.clearTimeout(debounceTimer);
            debounceTimer = window.setTimeout(() => void loadOverview(), 450);
          }
        } catch {
          // ignore stream parse error
        }
      };
    });

    return () => {
      if (debounceTimer) window.clearTimeout(debounceTimer);
      es?.close();
    };
  }, [loadOverview]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        searchRef.current?.focus();
      }
      if (
        e.code === "Space" &&
        tab === "3d" &&
        !["INPUT", "TEXTAREA"].includes((document.activeElement?.tagName || "").toUpperCase())
      ) {
        e.preventDefault();
        setPlaying((p) => !p);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [tab]);

  const filteredScenes = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (overview?.scenes3d ?? []).filter((s) => !q || (s.title || s.id).toLowerCase().includes(q));
  }, [overview, query]);

  const filteredRuns = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (overview?.runs ?? []).filter(
      (r) => !q || (r.title || r.id).toLowerCase().includes(q) || r.kind.toLowerCase().includes(q)
    );
  }, [overview, query]);

  const activeParts = useMemo(() => {
    if (!selectedScene) return [];
    if (selectedScene.frames?.length) {
      return selectedScene.frames[Math.max(0, Math.min(selectedScene.frames.length - 1, frameIndex))]?.parts ?? [];
    }
    return selectedScene.parts ?? [];
  }, [selectedScene, frameIndex]);

  const openScene = async (id: string) => {
    const detail = await studioApi.scene(id);
    setSelectedScene(detail);
    setSelectedPart(null);
    setFrameIndex(0);
    setPlaying((detail.frames?.length ?? 0) > 1);
    setTab("3d");
  };

  const openRun = async (id: string, kind: string) => {
    const detail = await studioApi.run(id);
    setSelectedRun(detail);
    setSelectedSlotItem(null);
    if (kind === "audit") setTab("audit");
    else if (kind === "profile" || kind === "trace") setTab("spark");
    else if (detail.inventory || detail.inventories?.length) setTab("gui");
    else setTab("runs");
  };

  const runLivePreview = async () => {
    if (!spawnInput.trim()) return;
    setSubmitting(true);
    try {
      const res = await studioApi.preview3d(spawnInput, "Hızlı 3D Önizleme");
      await loadOverview();
      await openScene(res.scene_id);
      setShowComposer(false);
      setSpawnInput("");
    } finally {
      setSubmitting(false);
    }
  };

  const inv = selectedRun?.inventory || selectedRun?.inventories?.[0];
  const invItems = inv?.items ?? inv?.slots ?? [];
  const allAuditFindings = selectedRun?.security_findings ?? selectedRun?.audit?.security_findings ?? [];
  const visibleAuditFindings = allAuditFindings.filter(
    (f) => auditFilter === "all" || f.severity.toLowerCase() === auditFilter
  );

  return (
    <div className="flex h-screen flex-col bg-[var(--bg-ground)] text-[var(--fg-primary)]">
      {/* Top Shell Header */}
      <header className="flex h-14 shrink-0 items-center justify-between gap-4 border-b border-[var(--border-subtle)] bg-[var(--bg-rail)] px-5">
        <div className="flex items-center gap-3">
          <div className="grid h-8 w-8 place-items-center rounded-xl bg-[var(--accent-ember)] text-xs font-bold text-white shadow-[0_4px_14px_rgba(234,88,12,0.4)]">
            EW
          </div>
          <div className="flex items-center gap-2.5">
            <span className="text-[15px] font-semibold tracking-tight">EnsWright Studio</span>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                sseLive
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                  : "border-[var(--border-subtle)] bg-[var(--bg-control)] text-[var(--fg-secondary)]"
              }`}
            >
              <span className={`h-1.5 w-1.5 rounded-full ${sseLive ? "bg-emerald-400" : "bg-amber-400"}`} />
              {sseLive ? "Canlı Bağlantı" : "Bağlanıyor"}
            </span>
          </div>
        </div>

        <div className="relative max-w-md flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--fg-muted)]" />
          <input
            ref={searchRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Sahne, animasyon veya test koşusu ara..."
            className="h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-ground)] pl-9 pr-16 text-xs text-[var(--fg-primary)] placeholder:text-[var(--fg-muted)] transition focus:border-[var(--accent-ember-bright)] focus:outline-none"
          />
          <kbd className="tabular pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-plane)] px-1.5 py-0.5 text-[11px] text-[var(--fg-muted)]">
            Ctrl K
          </kbd>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => {
              setTab("3d");
              setShowComposer((v) => !v);
            }}
            className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-[var(--accent-ember)] px-3.5 text-xs font-semibold text-white shadow-[0_4px_12px_rgba(234,88,12,0.3)] transition hover:bg-[var(--accent-ember-bright)]"
          >
            <Plus className="h-4 w-4" /> Komut Önizle
          </button>
          <button
            onClick={() => void loadOverview()}
            className="inline-flex h-9 items-center gap-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-control)] px-3 text-xs font-medium text-[var(--fg-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--fg-primary)]"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Yenile
          </button>
        </div>
      </header>

      {/* Main Layout */}
      <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[292px_1fr]">
        {/* Left Navigation Rail with Clean Segmented Switcher */}
        <aside className="flex min-h-0 flex-col border-r border-[var(--border-subtle)] bg-[var(--bg-rail)]">
          <div className="p-3 pb-2">
            <div className="grid grid-cols-2 gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-ground)] p-1">
              <button
                onClick={() => setRailMode("scenes")}
                className={`inline-flex items-center justify-center gap-1.5 rounded-lg py-1.5 text-xs font-semibold transition ${
                  railMode === "scenes"
                    ? "bg-[var(--bg-control)] text-[var(--fg-primary)] shadow-sm"
                    : "text-[var(--fg-secondary)] hover:text-[var(--fg-primary)]"
                }`}
              >
                <Layers className="h-3.5 w-3.5 text-orange-400" />
                3D Sahneler
                <span className="tabular text-[var(--fg-muted)]">({filteredScenes.length})</span>
              </button>
              <button
                onClick={() => setRailMode("runs")}
                className={`inline-flex items-center justify-center gap-1.5 rounded-lg py-1.5 text-xs font-semibold transition ${
                  railMode === "runs"
                    ? "bg-[var(--bg-control)] text-[var(--fg-primary)] shadow-sm"
                    : "text-[var(--fg-secondary)] hover:text-[var(--fg-primary)]"
                }`}
              >
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                Koşular
                <span className="tabular text-[var(--fg-muted)]">({filteredRuns.length})</span>
              </button>
            </div>
          </div>

          <div className="flex-1 overflow-y-auto px-3 pb-4">
            {railMode === "scenes" ? (
              <div className="flex flex-col gap-1.5">
                {filteredScenes.length === 0 && (
                  <p className="px-2 py-6 text-center text-xs text-[var(--fg-muted)]">
                    Aramayla eşleşen 3D sahne bulunamadı.
                  </p>
                )}
                {filteredScenes.map((s) => {
                  const fc = s.frame_count ?? 1;
                  const active = selectedScene?.id === s.id;
                  return (
                    <button
                      key={s.id}
                      onClick={() => void openScene(s.id)}
                      className={`flex w-full flex-col gap-1 rounded-xl border p-3 text-left transition ${
                        active
                          ? "border-orange-500/50 bg-[var(--accent-ember-tint)]"
                          : "border-transparent bg-[var(--bg-plane)]/60 hover:border-[var(--border-subtle)] hover:bg-[var(--bg-plane)]"
                      }`}
                    >
                      <span className="line-clamp-2 text-xs font-semibold leading-snug text-[var(--fg-primary)]">
                        {s.title}
                      </span>
                      <div className="flex items-center justify-between pt-0.5 text-xs text-[var(--fg-secondary)]">
                        <span>{fc > 1 ? "Canlı Animasyon" : "Statik Model"}</span>
                        <span className="tabular rounded-md bg-[var(--bg-control)] px-2 py-0.5 text-[11px] font-medium text-orange-300">
                          {fc > 1 ? `${fc} kare` : `${s.parts} parça`}
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>
            ) : (
              <div className="flex flex-col gap-1">
                {filteredRuns.length === 0 && (
                  <p className="px-2 py-6 text-center text-xs text-[var(--fg-muted)]">
                    Aramayla eşleşen test koşusu bulunamadı.
                  </p>
                )}
                {filteredRuns.map((r) => {
                  const active = selectedRun?.id === r.id;
                  const dotColor =
                    r.status === "passed"
                      ? "bg-emerald-400"
                      : r.status === "failed"
                        ? "bg-rose-400"
                        : "bg-amber-400";
                  return (
                    <button
                      key={r.id}
                      onClick={() => void openRun(r.id, r.kind)}
                      className={`flex w-full flex-col gap-1 rounded-xl border px-3 py-2.5 text-left transition ${
                        active
                          ? "border-orange-500/50 bg-[var(--accent-ember-tint)]"
                          : "border-transparent hover:bg-[var(--bg-plane)]"
                      }`}
                    >
                      <div className="flex items-center gap-2">
                        <span className={`h-2 w-2 shrink-0 rounded-full ${dotColor}`} />
                        <span className="truncate text-xs font-medium text-[var(--fg-primary)]">
                          {r.title}
                        </span>
                      </div>
                      <div className="flex items-center justify-between pl-4 text-xs text-[var(--fg-muted)]">
                        <span>{r.kind}</span>
                        {r.duration_ms != null && <span className="tabular">{r.duration_ms} ms</span>}
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </aside>

        {/* Main Work Area */}
        <main className="flex min-h-0 flex-col overflow-hidden">
          {/* Primary Mode Tabs */}
          <div className="flex items-center justify-between gap-4 border-b border-[var(--border-subtle)] bg-[var(--bg-rail)]/50 px-6">
            <nav className="flex min-w-0 gap-1 overflow-x-auto">
              {(
                [
                  ["3d", "3D Sahne & Animasyon", Box],
                  ["live", "Canlı İzleme (Live)", Camera],
                  ["gui", "Oyun İçi Menü (GUI)", Package],
                  ["audit", "Güvenlik Raporu", ShieldCheck],
                  ["runs", "Test & Matris Sonuçları", CheckCircle2],
                  ["spark", "Performans & İz Kaydı", Activity],
                ] as const
              ).map(([id, label, Icon]) => (
                <button
                  key={id}
                  onClick={() => setTab(id)}
                  className={`inline-flex shrink-0 items-center gap-2 border-b-2 px-3.5 py-3 text-xs font-semibold transition ${
                    tab === id
                      ? "border-[var(--accent-ember-bright)] text-[var(--fg-primary)]"
                      : "border-transparent text-[var(--fg-secondary)] hover:text-[var(--fg-primary)]"
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  {label}
                </button>
              ))}
            </nav>

            {overview && (
              <div className="tabular hidden shrink-0 items-center gap-4 text-xs text-[var(--fg-secondary)] xl:flex">
                <span>{overview.counts.scenes3d} sahne</span>
                <span>·</span>
                <span>
                  {overview.counts.passed}/{overview.counts.runs} başarılı koşu
                </span>
              </div>
            )}
          </div>

          {/* Inline Command Composer Bar (Non-modal, appears cleanly when triggered) */}
          {showComposer && (
            <div className="border-b border-[var(--border-subtle)] bg-[var(--bg-plane)] px-6 py-4">
              <div className="flex flex-col gap-2.5 max-w-4xl">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-semibold text-[var(--fg-primary)]">
                    Minecraft BlockDisplay Komutu veya JSON Model Önizle
                  </h3>
                  <button
                    onClick={() => setShowComposer(false)}
                    className="text-xs text-[var(--fg-secondary)] hover:text-[var(--fg-primary)]"
                  >
                    Kapat
                  </button>
                </div>
                <div className="flex gap-2.5">
                  <textarea
                    value={spawnInput}
                    onChange={(e) => setSpawnInput(e.target.value)}
                    placeholder='/summon minecraft:block_display ~ ~ ~ {block_state:{Name:"minecraft:diamond_block"},transformation:{scale:[1f,1f,1f]}}'
                    className="tabular h-20 flex-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-ground)] p-3 text-xs text-[var(--fg-primary)] placeholder:text-[var(--fg-muted)] focus:border-[var(--accent-ember-bright)] focus:outline-none"
                  />
                  <button
                    disabled={submitting || !spawnInput.trim()}
                    onClick={() => void runLivePreview()}
                    className="self-end rounded-xl bg-[var(--accent-ember)] px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-[var(--accent-ember-bright)] disabled:opacity-50"
                  >
                    {submitting ? "Önizleniyor..." : "3D Sahnede Aç"}
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* Active Workspace Content */}
          <div className="flex-1 overflow-y-auto p-6">
            {tab === "live" && <LiveView runId={selectedRun?.id ?? null} />}

            {tab === "3d" && (
              <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-[1fr_320px]">
                <Viewport3D
                  scene={selectedScene}
                  frameIndex={frameIndex}
                  setFrameIndex={setFrameIndex}
                  playing={playing}
                  setPlaying={setPlaying}
                  selectedPart={selectedPart}
                  onSelectPart={setSelectedPart}
                />

                {/* Clean Right Property Inspector (No nested cards, clear spacing) */}
                <div className="flex flex-col gap-5 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-plane)] p-5">
                  <div>
                    <h3 className="mb-3 text-sm font-semibold text-[var(--fg-primary)]">
                      Seçili Parça Özellikleri
                    </h3>
                    {selectedPart ? (
                      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-xs">
                        <dt className="text-[var(--fg-secondary)]">Materyal</dt>
                        <dd className="tabular text-right font-medium text-orange-300">
                          {(selectedPart.material || selectedPart.kind || "block").replace("minecraft:", "")}
                        </dd>
                        <dt className="text-[var(--fg-secondary)]">İçerik</dt>
                        <dd className="truncate text-right text-[var(--fg-primary)]">
                          {stripMcCodes(selectedPart.label || "-")}
                        </dd>
                        <dt className="text-[var(--fg-secondary)]">Konum (X, Y, Z)</dt>
                        <dd className="tabular text-right text-[var(--fg-primary)]">
                          {selectedPart.pos.map((n) => n.toFixed(2)).join(", ")}
                        </dd>
                        <dt className="text-[var(--fg-secondary)]">Ölçek</dt>
                        <dd className="tabular text-right text-[var(--fg-primary)]">
                          {selectedPart.scale.map((n) => n.toFixed(2)).join(" × ")}
                        </dd>
                      </dl>
                    ) : (
                      <p className="text-xs leading-relaxed text-[var(--fg-secondary)]">
                        Konum, ölçek ve dönüşüm değerlerini okumak için soldaki 3D sahnede herhangi bir bloğun veya parçacığın üzerine tıklayın.
                      </p>
                    )}
                  </div>

                  <div className="border-t border-[var(--border-subtle)] pt-4">
                    <h3 className="mb-2.5 text-sm font-semibold text-[var(--fg-primary)]">
                      Bu Karedeki Parçalar ({activeParts.length})
                    </h3>
                    <div className="flex max-h-60 flex-col gap-1 overflow-y-auto pr-1">
                      {activeParts.map((part, idx) => {
                        const mat = (part.material || part.kind || "block")
                          .replace("minecraft:", "")
                          .toLowerCase();
                        const isSel = selectedPart?.id === part.id;
                        return (
                          <button
                            key={`${part.id}-${idx}`}
                            onClick={() => setSelectedPart(part)}
                            className={`flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs transition ${
                              isSel
                                ? "bg-[var(--accent-ember-tint)] text-orange-200"
                                : "hover:bg-[var(--bg-control)] text-[var(--fg-secondary)]"
                            }`}
                          >
                            <span className="flex items-center gap-2 min-w-0">
                              {part.kind !== "text_display" ? (
                                <img
                                  src={`/api/mc-texture/${encodeURIComponent(mat.replace(/[^a-z0-9_]+/g, ""))}.png`}
                                  alt={mat}
                                  style={{ imageRendering: "pixelated" }}
                                  className="h-4 w-4 shrink-0 rounded-xs"
                                />
                              ) : (
                                <span className="h-2 w-2 shrink-0 rounded-full bg-orange-400" />
                              )}
                              <span className="truncate font-medium text-[var(--fg-primary)]">
                                {part.kind === "text_display"
                                  ? stripMcCodes(part.label || "Hologram")
                                  : mat}
                              </span>
                            </span>
                            <span className="tabular shrink-0 text-[11px] text-[var(--fg-muted)]">
                              {part.scale.map((n) => n.toFixed(1)).join("×")}
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                </div>
              </div>
            )}

            {tab === "gui" && (
              <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-[auto_340px]">
                <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-plane)] p-6">
                  {!inv ? (
                    <div className="py-8 text-center">
                      <p className="text-sm font-medium text-[var(--fg-primary)]">
                        Seçili koşuda yakalanmış bir oyun içi menü bulunmuyor.
                      </p>
                      <p className="mt-1 text-xs text-[var(--fg-secondary)]">
                        Sol taraftan Koşular sekmesine geçip EnsStone Live Paper 1.21.4 kaydını seçin.
                      </p>
                    </div>
                  ) : (
                    <>
                      <div className="mb-4 flex items-center justify-between gap-4">
                        <h2 className="text-base font-semibold text-[var(--fg-primary)]">
                          {stripMcCodes(inv.title || "Envanter Menüsü")}
                        </h2>
                        <span className="tabular text-xs text-[var(--fg-secondary)]">
                          {inv.size ?? 27} slot · {invItems.length} dolu eşya
                        </span>
                      </div>
                      <div className="grid grid-cols-9 gap-2">
                        {Array.from({ length: Math.min(63, Math.max(27, inv.size ?? 27)) }, (_, i) => {
                          const it = invItems.find((x) => x.slot === i);
                          const mat = (it?.material || it?.name || "")
                            .replace("minecraft:", "")
                            .replace(/^AIR$/i, "");
                          const texKey = mat.toLowerCase().replace(/[^a-z0-9_]+/g, "");
                          const amt = it?.amount ?? it?.count ?? 1;
                          const isSelected = selectedSlotItem?.slot === i;
                          return (
                            <button
                              key={i}
                              onClick={() => setSelectedSlotItem(it ?? { slot: i, material: "BOŞ" })}
                              onMouseEnter={() => it && setSelectedSlotItem(it)}
                              title={it ? `${stripMcCodes(it.name || mat)} (${mat})` : `Slot ${i}`}
                              className={`relative flex h-14 w-14 items-center justify-center rounded-xl border transition ${
                                isSelected
                                  ? "border-orange-400 bg-[var(--accent-ember-tint)]"
                                  : mat
                                    ? "border-[var(--border-strong)] bg-[var(--bg-control)] hover:border-orange-400/60"
                                    : "border-[var(--border-subtle)] bg-[var(--bg-ground)] text-[var(--fg-muted)]"
                              }`}
                            >
                              {mat ? (
                                <img
                                  src={`/api/mc-texture/${encodeURIComponent(texKey)}.png`}
                                  alt={mat}
                                  style={{ imageRendering: "pixelated" }}
                                  className="h-8 w-8 object-contain"
                                />
                              ) : (
                                <span className="tabular text-xs">{i}</span>
                              )}
                              {it && amt > 1 && (
                                <span className="tabular absolute bottom-1 right-1.5 text-xs font-semibold text-orange-300">
                                  {amt}
                                </span>
                              )}
                            </button>
                          );
                        })}
                      </div>
                    </>
                  )}
                </div>

                {/* Authentic Item Lore Inspector */}
                <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-plane)] p-5">
                  <h3 className="mb-3 text-sm font-semibold text-[var(--fg-primary)]">
                    Slot ve Eşya Detayı
                  </h3>
                  {selectedSlotItem ? (
                    <div className="flex flex-col gap-2 text-xs">
                      <div className="text-sm font-semibold text-orange-300">
                        {stripMcCodes(selectedSlotItem.name || selectedSlotItem.material || "Boş Slot")}
                      </div>
                      <div className="tabular text-[var(--fg-secondary)]">
                        Slot #{selectedSlotItem.slot} · {selectedSlotItem.material || "AIR"}
                      </div>
                    </div>
                  ) : (
                    <p className="text-xs leading-relaxed text-[var(--fg-secondary)]">
                      Eşya adını ve slot numarasını görmek için menüdeki herhangi bir kutucuğun üzerine gelin veya tıklayın.
                    </p>
                  )}
                </div>
              </div>
            )}

            {tab === "audit" && (
              <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-plane)] p-6">
                {selectedRun?.kind !== "audit" ? (
                  <div className="py-8 text-center">
                    <p className="text-sm font-medium text-[var(--fg-primary)]">
                      Henüz bir güvenlik denetimi seçilmedi.
                    </p>
                    <p className="mt-1 text-xs text-[var(--fg-secondary)]">
                      Sol taraftaki Koşular listesinden Audit kaydına tıklayın.
                    </p>
                  </div>
                ) : (
                  <>
                    <div className="mb-5 flex flex-wrap items-center justify-between gap-4">
                      <h2 className="text-base font-semibold text-[var(--fg-primary)]">
                        {selectedRun.title}
                      </h2>
                      <div className="flex flex-wrap gap-1.5">
                        {[
                          ["all", `Tümü (${allAuditFindings.length})`],
                          ["high", "Yüksek Risk"],
                          ["medium", "Orta"],
                          ["warn", "Uyarı"],
                          ["info", "Bilgi"],
                        ].map(([key, lbl]) => (
                          <button
                            key={key}
                            onClick={() => setAuditFilter(key)}
                            className={`rounded-lg px-3 py-1 text-xs font-medium transition ${
                              auditFilter === key
                                ? "bg-[var(--accent-ember)] text-white"
                                : "bg-[var(--bg-control)] text-[var(--fg-secondary)] hover:text-[var(--fg-primary)]"
                            }`}
                          >
                            {lbl}
                          </button>
                        ))}
                      </div>
                    </div>

                    <div className="divide-y divide-[var(--border-subtle)] border-t border-[var(--border-subtle)]">
                      {visibleAuditFindings.map((f, i) => (
                        <div key={i} className="flex items-start justify-between gap-4 py-3.5 text-xs">
                          <div className="min-w-0 space-y-1">
                            <div className="font-semibold text-[var(--fg-primary)]">{f.code}</div>
                            <div className="text-[var(--fg-secondary)]">{f.message}</div>
                            {(f.class || f.file) && (
                              <div className="tabular text-[var(--fg-muted)]">{f.class || f.file}</div>
                            )}
                          </div>
                          <span
                            className={`shrink-0 rounded-md px-2.5 py-1 text-[11px] font-semibold uppercase ${
                              f.severity === "high"
                                ? "bg-rose-500/15 text-rose-300"
                                : f.severity === "medium" || f.severity === "warn"
                                  ? "bg-amber-500/15 text-amber-300"
                                  : "bg-[var(--bg-control)] text-[var(--fg-secondary)]"
                            }`}
                          >
                            {f.severity}
                          </span>
                        </div>
                      ))}
                    </div>
                  </>
                )}
              </div>
            )}

            {tab === "runs" && (
              <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-plane)] p-6">
                {!selectedRun ? (
                  <p className="text-xs text-[var(--fg-secondary)]">Sol taraftan Koşular sekmesine geçip bir test seçin.</p>
                ) : (
                  <>
                    <div className="mb-5 flex items-center justify-between gap-4">
                      <h2 className="text-base font-semibold text-[var(--fg-primary)]">
                        {selectedRun.title}
                      </h2>
                      <span
                        className={`rounded-full px-3 py-1 text-xs font-semibold ${
                          selectedRun.status === "passed"
                            ? "bg-emerald-500/15 text-emerald-300"
                            : "bg-rose-500/15 text-rose-300"
                        }`}
                      >
                        {selectedRun.status === "passed" ? "BAŞARILI" : "HATALI"}
                      </span>
                    </div>

                    {selectedRun.results && (
                      <table className="w-full text-left text-xs">
                        <thead className="border-b border-[var(--border-subtle)] text-[var(--fg-muted)]">
                          <tr>
                            <th className="py-2.5 font-semibold">Sunucu Hedefi</th>
                            <th className="py-2.5 font-semibold">Durum</th>
                            <th className="py-2.5 font-semibold">Derleme</th>
                            <th className="py-2.5 text-right font-semibold">Açılış Süresi</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[var(--border-subtle)]">
                          {selectedRun.results.map((row) => (
                            <tr key={row.target}>
                              <td className="tabular py-3 font-medium">{row.target}</td>
                              <td className="py-3">
                                <span className={row.passed ? "text-emerald-400" : "text-rose-400"}>
                                  {row.passed ? "Geçti" : "Kaldı"}
                                </span>
                              </td>
                              <td className="tabular py-3 text-[var(--fg-secondary)]">{row.build ?? "-"}</td>
                              <td className="tabular py-3 text-right">
                                {row.startup_seconds != null ? `${row.startup_seconds} sn` : "-"}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}

                    {selectedRun.checks && (
                      <div className="divide-y divide-[var(--border-subtle)] border-t border-[var(--border-subtle)]">
                        {selectedRun.checks.map((ch, idx) => (
                          <div key={idx} className="flex items-center justify-between py-3 text-xs">
                            <span className="text-[var(--fg-primary)]">{ch.name}</span>
                            <span
                              className={`font-semibold ${
                                ch.passed ? "text-emerald-400" : "text-rose-400"
                              }`}
                            >
                              {ch.passed ? "Geçti" : "Kaldı"}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}

                    <button
                      onClick={() => setShowRawJson((v) => !v)}
                      className="mt-5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-control)] px-3.5 py-1.5 text-xs font-medium text-[var(--fg-secondary)] hover:text-[var(--fg-primary)]"
                    >
                      {showRawJson ? "Ham JSON Verisini Gizle" : "Ham JSON Verisini Göster"}
                    </button>
                    {showRawJson && (
                      <pre className="tabular mt-3 max-h-96 overflow-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-ground)] p-4 text-xs text-[var(--fg-secondary)]">
                        {JSON.stringify(selectedRun, null, 2)}
                      </pre>
                    )}
                  </>
                )}
              </div>
            )}

            {tab === "spark" && (
              <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-plane)] p-6">
                {selectedRun?.kind === "profile" ? (
                  <div className="space-y-4">
                    <h2 className="text-base font-semibold text-[var(--fg-primary)]">
                      Spark+ Eklenti Yükü ve Ana Thread Analizi
                    </h2>
                    {(selectedRun.plugin_attribution ?? []).map((p) => {
                      const maxW = Math.max(1, ...(selectedRun.plugin_attribution ?? []).map((x) => x.weight));
                      return (
                        <div key={p.package} className="space-y-1.5">
                          <div className="tabular flex justify-between text-xs">
                            <span>{p.package}</span>
                            <span className="text-[var(--fg-secondary)]">{p.weight} ms</span>
                          </div>
                          <div className="h-2 overflow-hidden rounded-full bg-[var(--bg-ground)]">
                            <div
                              className="h-full rounded-full bg-[var(--accent-ember-bright)]"
                              style={{ width: `${Math.max(4, Math.round((p.weight / maxW) * 100))}%` }}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                ) : selectedRun?.kind === "trace" || selectedRun?.frames ? (
                  <div>
                    <h2 className="mb-4 text-base font-semibold text-[var(--fg-primary)]">
                      Olay ve Animasyon İz Kaydı ({selectedRun.frames?.length ?? 0} adım)
                    </h2>
                    <div className="divide-y divide-[var(--border-subtle)] border-t border-[var(--border-subtle)]">
                      {(selectedRun.frames ?? []).map((fr) => (
                        <div key={fr.index} className="tabular flex items-center justify-between gap-4 py-2.5 text-xs">
                          <span className="text-[var(--fg-primary)]">
                            #{fr.index} (+{fr.elapsed_ms} ms) · {fr.kind}
                          </span>
                          <span className="truncate text-[var(--fg-secondary)]">
                            {JSON.stringify(fr.payload ?? {}).slice(0, 90)}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                ) : (
                  <p className="py-6 text-center text-xs text-[var(--fg-secondary)]">
                    Performans profili veya iz kaydı görmek için sol taraftaki Koşular sekmesinden bir trace ya da profile seçin.
                  </p>
                )}
              </div>
            )}
          </div>
        </main>
      </div>
    </div>
  );
}
