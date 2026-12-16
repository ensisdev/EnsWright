"use client";

import React, { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import {
  Box,
  ChevronLeft,
  ChevronRight,
  Grid,
  Maximize2,
  Pause,
  Play,
  RotateCw,
  Sparkles,
} from "lucide-react";
import type { Part3D, Scene3DDetail } from "@/lib/types";

interface Viewport3DProps {
  scene: Scene3DDetail | null;
  frameIndex: number;
  setFrameIndex: React.Dispatch<React.SetStateAction<number>>;
  playing: boolean;
  setPlaying: React.Dispatch<React.SetStateAction<boolean>>;
  selectedPart: Part3D | null;
  onSelectPart: (part: Part3D | null) => void;
}

const textureLoader = new THREE.TextureLoader();
const textureCache = new Map<string, { tex: THREE.Texture; ready: boolean; waiters: Array<() => void> }>();
const textTexCache = new Map<string, THREE.CanvasTexture>();

export function stripMcCodes(raw: string): string {
  return (raw || "")
    .replace(/§x(§[0-9a-fA-F]){6}/g, "")
    .replace(/§[0-9a-fk-orA-FK-OR]/g, "")
    .trim();
}

function makeHologramTexture(rawText: string): THREE.CanvasTexture {
  const clean = stripMcCodes(rawText) || "Metin Hologram";
  const cached = textTexCache.get(clean);
  if (cached) return cached;

  const lines = clean.split("\n").slice(0, 3);
  const canvas = document.createElement("canvas");
  canvas.width = 560;
  canvas.height = 152;
  const ctx = canvas.getContext("2d")!;
  ctx.fillStyle = "rgba(14, 16, 22, 0.90)";
  ctx.roundRect(8, 8, 544, 136, 16);
  ctx.fill();
  ctx.strokeStyle = "rgba(249, 115, 22, 0.72)";
  ctx.lineWidth = 3;
  ctx.stroke();

  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  lines.forEach((ln, idx) => {
    ctx.font = idx === 0 ? "700 27px system-ui, sans-serif" : "600 21px ui-monospace, monospace";
    ctx.fillStyle = idx === 0 ? "#fed7aa" : "#e2e8f0";
    const y = lines.length === 1 ? 76 : 44 + idx * 36;
    ctx.fillText(ln.slice(0, 38), 280, y);
  });

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  textTexCache.set(clean, tex);
  return tex;
}

function attachMinecraftTexture(materialName: string, mat: THREE.MeshStandardMaterial) {
  const clean =
    (materialName || "stone")
      .toLowerCase()
      .replace(/^minecraft:/, "")
      .split("[")[0]
      .replace(/[^a-z0-9_]+/g, "") || "stone";

  let entry = textureCache.get(clean);
  if (!entry) {
    const record = { tex: null as unknown as THREE.Texture, ready: false, waiters: [] as Array<() => void> };
    const tex = textureLoader.load(`/api/mc-texture/${encodeURIComponent(clean)}.png`, () => {
      record.ready = true;
      record.waiters.splice(0).forEach((fn) => fn());
    });
    tex.magFilter = THREE.NearestFilter;
    tex.minFilter = THREE.NearestFilter;
    tex.colorSpace = THREE.SRGBColorSpace;
    record.tex = tex;
    textureCache.set(clean, record);
    entry = record;
  }

  if (entry.ready) {
    mat.color.set(0xffffff);
    mat.map = entry.tex;
    mat.needsUpdate = true;
  } else {
    const texRef = entry.tex;
    entry.waiters.push(() => {
      mat.color.set(0xffffff);
      mat.map = texRef;
      mat.needsUpdate = true;
    });
  }
}

function lerpVec(a: [number, number, number], b: [number, number, number], t: number): [number, number, number] {
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
}

export default function Viewport3D({
  scene,
  frameIndex,
  setFrameIndex,
  playing,
  setPlaying,
  selectedPart,
  onSelectPart,
}: Viewport3DProps) {
  const mountRef = useRef<HTMLDivElement | null>(null);
  const [speed, setSpeed] = useState(1);
  const [autoOrbit, setAutoOrbit] = useState(false);
  const [showGrid, setShowGrid] = useState(true);
  const [wireframe, setWireframe] = useState(false);
  const [boostShards, setBoostShards] = useState(true);

  const animClockRef = useRef<{ acc: number; subT: number }>({ acc: 0, subT: 0 });
  const threeRef = useRef<{
    renderer: THREE.WebGLRenderer;
    camera: THREE.PerspectiveCamera;
    controls: OrbitControls;
    group: THREE.Group;
    grid: THREE.GridHelper;
    meshes: Array<{ mesh: THREE.Object3D; part: Part3D }>;
    sceneKey: string;
    fixedCenter: THREE.Vector3;
  } | null>(null);

  const frames = scene?.frames && scene.frames.length > 0 ? scene.frames : null;
  const safeIdx = frames ? Math.max(0, Math.min(frames.length - 1, frameIndex)) : 0;
  const activeFrame = frames ? frames[safeIdx] : null;
  const nextFrame = frames && frames.length > 1 ? frames[(safeIdx + 1) % frames.length] : null;
  const parts: Part3D[] = activeFrame ? activeFrame.parts : scene?.parts ?? [];
  const maxFrameParts = frames ? Math.max(1, ...frames.map((f) => f.parts.length)) : Math.max(1, parts.length);

  useEffect(() => {
    if (!playing || !frames || frames.length <= 1) return;
    const stepMs = Math.max(55, Math.round(125 / speed));
    let last = performance.now();
    let raf = 0;
    const step = (now: number) => {
      const dt = Math.min(60, now - last);
      last = now;
      animClockRef.current.acc += dt;
      if (animClockRef.current.acc >= stepMs) {
        animClockRef.current.acc %= stepMs;
        setFrameIndex((prev) => (prev + 1 < frames.length ? prev + 1 : 0));
      }
      animClockRef.current.subT = animClockRef.current.acc / stepMs;
      raf = window.requestAnimationFrame(step);
    };
    raf = window.requestAnimationFrame(step);
    return () => window.cancelAnimationFrame(raf);
  }, [playing, frames, speed, setFrameIndex]);

  useEffect(() => {
    const container = mountRef.current;
    if (!container) return;

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(container.clientWidth || 720, container.clientHeight || 460);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    container.appendChild(renderer.domElement);

    const webScene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(
      44,
      (container.clientWidth || 720) / (container.clientHeight || 460),
      0.1,
      200
    );
    camera.position.set(3.2, 2.5, 3.6);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.target.set(0, 0.75, 0);

    webScene.add(new THREE.AmbientLight(0xfff7ed, 1.2));
    const keyLight = new THREE.DirectionalLight(0xffffff, 1.45);
    keyLight.position.set(8, 14, 10);
    webScene.add(keyLight);
    const rimLight = new THREE.DirectionalLight(0xf97316, 0.48);
    rimLight.position.set(-8, 5, -9);
    webScene.add(rimLight);

    const grid = new THREE.GridHelper(14, 14, 0x2e3444, 0x1b1f2a);
    webScene.add(grid);
    webScene.add(new THREE.AxesHelper(1.4));

    const group = new THREE.Group();
    webScene.add(group);

    threeRef.current = {
      renderer,
      camera,
      controls,
      group,
      grid,
      meshes: [],
      sceneKey: "",
      fixedCenter: new THREE.Vector3(),
    };

    const raycaster = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    let downX = 0;
    let downY = 0;

    const onDown = (e: PointerEvent) => {
      downX = e.clientX;
      downY = e.clientY;
    };
    const onUp = (e: PointerEvent) => {
      if (Math.hypot(e.clientX - downX, e.clientY - downY) > 5 || !threeRef.current) return;
      const rect = renderer.domElement.getBoundingClientRect();
      pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
      pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(pointer, camera);
      const hits = raycaster.intersectObjects(threeRef.current.group.children, false);
      if (hits.length > 0) {
        const entry = threeRef.current.meshes.find((m) => m.mesh === hits[0].object);
        if (entry) onSelectPart(entry.part);
      } else {
        onSelectPart(null);
      }
    };
    renderer.domElement.addEventListener("pointerdown", onDown);
    renderer.domElement.addEventListener("pointerup", onUp);

    let rafId = 0;
    const renderLoop = () => {
      rafId = window.requestAnimationFrame(renderLoop);
      controls.update();
      renderer.render(webScene, camera);
    };
    renderLoop();

    const ro = new ResizeObserver(() => {
      if (!container) return;
      const w = container.clientWidth || 720;
      const h = container.clientHeight || 460;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    });
    ro.observe(container);

    return () => {
      window.cancelAnimationFrame(rafId);
      ro.disconnect();
      renderer.domElement.removeEventListener("pointerdown", onDown);
      renderer.domElement.removeEventListener("pointerup", onUp);
      controls.dispose();
      renderer.dispose();
      if (renderer.domElement.parentNode === container) container.removeChild(renderer.domElement);
    };
  }, [onSelectPart]);

  useEffect(() => {
    const ctx = threeRef.current;
    if (!ctx) return;
    ctx.grid.visible = showGrid;
    ctx.controls.autoRotate = autoOrbit;
    ctx.controls.autoRotateSpeed = 2.0;
  }, [showGrid, autoOrbit]);

  const resetCameraToScene = () => {
    const ctx = threeRef.current;
    if (!ctx || !scene) return;
    const allParts = scene.frames?.length ? scene.frames[0]?.parts ?? [] : scene.parts ?? [];
    const box = new THREE.Box3();
    for (const p of allParts) box.expandByPoint(new THREE.Vector3(p.pos[0], p.pos[1], p.pos[2]));
    if (!box.isEmpty()) {
      box.getCenter(ctx.fixedCenter);
      const size = new THREE.Vector3();
      box.getSize(size);
      const radius = Math.max(3.0, Math.min(7.2, size.length() * 1.2));
      ctx.camera.position.set(radius * 1.05, radius * 0.88, radius * 1.15);
      ctx.controls.target.set(0, 0.72, 0);
      ctx.controls.update();
    }
  };

  useEffect(() => {
    const ctx = threeRef.current;
    if (!ctx || !scene) return;
    const skey = scene.id || "";
    if (ctx.sceneKey === skey) return;
    ctx.sceneKey = skey;
    resetCameraToScene();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scene]);

  useEffect(() => {
    const ctx = threeRef.current;
    if (!ctx) return;
    while (ctx.group.children.length > 0) {
      const child = ctx.group.children.pop() as THREE.Mesh;
      child.geometry?.dispose?.();
      if (Array.isArray(child.material)) child.material.forEach((m) => m.dispose());
      else child.material?.dispose?.();
    }
    ctx.meshes = [];

    if (!parts.length) return;
    const center = ctx.fixedCenter;
    ctx.grid.position.set(0, -0.5, 0);

    const nextMap = new Map<string, Part3D>();
    if (playing && nextFrame) {
      for (const np of nextFrame.parts) nextMap.set(np.id, np);
    }
    const subT = playing && nextFrame ? animClockRef.current.subT : 0;

    for (const p of parts) {
      const np = nextMap.get(p.id);
      const pos = np ? lerpVec(p.pos, np.pos, subT) : p.pos;
      const rawScl = np ? lerpVec(p.scale, np.scale, subT) : p.scale;
      const isSelected = selectedPart?.id === p.id;
      const isText = p.kind === "text_display";

      if (isText) {
        const spriteMat = new THREE.SpriteMaterial({
          map: makeHologramTexture(p.label || "Metin"),
          transparent: true,
        });
        const sprite = new THREE.Sprite(spriteMat);
        sprite.scale.set(1.7, 0.48, 1);
        sprite.position.set(pos[0] - center.x, pos[1] - center.y + 0.12, pos[2] - center.z);
        ctx.group.add(sprite);
        ctx.meshes.push({ mesh: sprite, part: p });
        continue;
      }

      const isTinyShard = rawScl[0] < 0.35 && rawScl[1] < 0.35 && rawScl[2] < 0.35;
      const mult = boostShards && isTinyShard ? 2.25 : 1.0;
      const scl: [number, number, number] = [rawScl[0] * mult, rawScl[1] * mult, rawScl[2] * mult];
      const [r, g, b] = p.color ?? [160, 175, 210];

      const geo = new THREE.BoxGeometry(Math.max(0.08, scl[0]), Math.max(0.08, scl[1]), Math.max(0.08, scl[2]));
      const mat = new THREE.MeshStandardMaterial({
        color: new THREE.Color(r / 255, g / 255, b / 255),
        roughness: 0.56,
        metalness: 0.1,
        wireframe,
        emissive: isSelected
          ? new THREE.Color(0xf97316)
          : isTinyShard
            ? new THREE.Color(0xc026d3)
            : new THREE.Color(0x000000),
        emissiveIntensity: isSelected ? 0.65 : isTinyShard ? 0.32 : 0,
      });
      attachMinecraftTexture(p.material || p.kind || "stone", mat);

      const mesh = new THREE.Mesh(geo, mat);
      mesh.position.set(pos[0] - center.x, pos[1] - center.y + 0.5, pos[2] - center.z);

      if (p.quat && p.quat.length === 4 && (p.quat[0] || p.quat[1] || p.quat[2] || Math.abs(p.quat[3] - 1) > 1e-4)) {
        const q1 = new THREE.Quaternion(p.quat[0], p.quat[1], p.quat[2], p.quat[3]).normalize();
        if (np?.quat?.length === 4) {
          const q2 = new THREE.Quaternion(np.quat[0], np.quat[1], np.quat[2], np.quat[3]).normalize();
          q1.slerp(q2, subT);
        }
        mesh.quaternion.copy(q1);
      } else if (p.euler && p.euler.length === 3) {
        mesh.rotation.set(p.euler[0], p.euler[1], p.euler[2]);
      }

      ctx.group.add(mesh);
      ctx.meshes.push({ mesh, part: p });
    }
  }, [parts, nextFrame, playing, wireframe, selectedPart, boostShards]);

  const setCameraPreset = (x: number, y: number, z: number) => {
    const ctx = threeRef.current;
    if (!ctx) return;
    ctx.camera.position.set(x, y, z);
    ctx.controls.target.set(0, 0.7, 0);
    ctx.controls.update();
  };

  return (
    <div className="flex flex-col overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-plane)] shadow-[0_18px_40px_rgba(0,0,0,0.45)]">
      {/* Stage Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border-subtle)] px-4 py-3">
        <div className="flex items-center gap-3 min-w-0">
          <h2 className="truncate text-[15px] font-semibold tracking-tight text-[var(--fg-primary)]">
            {scene ? scene.title : "3D BlockDisplay Sahnesi"}
          </h2>
          <span className="tabular shrink-0 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-control)] px-2 py-0.5 text-xs text-[var(--fg-secondary)]">
            {parts.length} parça
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {[
            ["İzometrik", 3.2, 2.5, 3.6],
            ["Ön", 0, 1.3, 4.4],
            ["Yan", 4.4, 1.3, 0],
            ["Üst", 0, 5.4, 0.01],
          ].map(([lbl, x, y, z]) => (
            <button
              key={String(lbl)}
              onClick={() => setCameraPreset(Number(x), Number(y), Number(z))}
              className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-control)] px-2.5 py-1 text-xs font-medium text-[var(--fg-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--fg-primary)]"
            >
              {lbl}
            </button>
          ))}
          <button
            onClick={resetCameraToScene}
            title="Kamerayı sahneye ortala"
            className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-control)] px-2.5 py-1 text-xs font-medium text-[var(--fg-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--fg-primary)]"
          >
            <Maximize2 className="h-3.5 w-3.5" /> Ortala
          </button>
          <button
            onClick={() => setBoostShards((v) => !v)}
            className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
              boostShards
                ? "border-orange-500/45 bg-[var(--accent-ember-tint)] text-orange-200"
                : "border-[var(--border-subtle)] bg-[var(--bg-control)] text-[var(--fg-secondary)]"
            }`}
          >
            <Sparkles className="h-3.5 w-3.5" /> Parçacık 2x
          </button>
          <button
            onClick={() => setShowGrid((v) => !v)}
            className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
              showGrid
                ? "border-orange-500/45 bg-[var(--accent-ember-tint)] text-orange-200"
                : "border-[var(--border-subtle)] bg-[var(--bg-control)] text-[var(--fg-secondary)]"
            }`}
          >
            <Grid className="h-3.5 w-3.5" /> Izgara
          </button>
          <button
            onClick={() => setWireframe((v) => !v)}
            className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
              wireframe
                ? "border-orange-500/45 bg-[var(--accent-ember-tint)] text-orange-200"
                : "border-[var(--border-subtle)] bg-[var(--bg-control)] text-[var(--fg-secondary)]"
            }`}
          >
            <Box className="h-3.5 w-3.5" /> Tel Kafes
          </button>
        </div>
      </div>

      {/* WebGL Canvas */}
      <div
        ref={mountRef}
        className="relative h-[460px] w-full bg-[radial-gradient(circle_at_50%_42%,#1a1e29_0%,#0c0d10_78%)]"
      >
        <div className="pointer-events-none absolute bottom-3 left-3.5 rounded-lg border border-[var(--border-subtle)] bg-[#0c0d10]/85 px-3 py-1.5 text-xs text-[var(--fg-secondary)]">
          Sol tık sürükle: Döndür · Sağ tık sürükle: Kaydır · Tekerlek: Yakınlaştır · Parçaya tıkla: Seç
        </div>
      </div>

      {/* Signature Move: Interactive Burst-Density Timeline & Transport */}
      <div className="flex flex-col gap-3 border-t border-[var(--border-subtle)] bg-[var(--bg-rail)] px-4 py-3.5">
        {frames && frames.length > 1 && (
          <div className="flex flex-col gap-1.5">
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-[var(--fg-primary)]">
                {activeFrame?.label || `Kare ${safeIdx + 1}`}
              </span>
              <span className="tabular text-[var(--fg-muted)]">
                Kare {safeIdx + 1} / {frames.length} · Turuncu sütunlar darbe ve parçalanma anlarını gösterir
              </span>
            </div>
            <div
              className="grid h-11 items-end gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-ground)] px-2 py-1.5"
              style={{ gridTemplateColumns: `repeat(${frames.length}, minmax(0, 1fr))` }}
            >
              {frames.map((fr, idx) => {
                const count = fr.parts.length;
                const isBurst = count > 2;
                const isActive = idx === safeIdx;
                const heightPct = Math.max(24, Math.round((count / maxFrameParts) * 100));
                return (
                  <button
                    key={idx}
                    onClick={() => {
                      setPlaying(false);
                      setFrameIndex(idx);
                    }}
                    title={`Kare ${idx + 1}: ${fr.label || ""} (${count} parça)`}
                    className="group relative flex h-full w-full items-end justify-center focus:outline-none"
                  >
                    <span
                      style={{ height: `${heightPct}%` }}
                      className={`w-full rounded-sm transition-all duration-150 ${
                        isActive
                          ? "bg-orange-400 shadow-[0_0_10px_rgba(251,146,60,0.65)]"
                          : isBurst
                            ? "bg-orange-600/70 group-hover:bg-orange-400"
                            : "bg-[#2b3140] group-hover:bg-[#424b61]"
                      }`}
                    />
                  </button>
                );
              })}
            </div>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2.5">
          <button
            onClick={() => setPlaying((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[var(--accent-ember)] px-3.5 py-1.5 text-xs font-semibold text-white shadow-[0_4px_12px_rgba(234,88,12,0.35)] transition hover:bg-[var(--accent-ember-bright)]"
          >
            {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
            {playing ? "Duraklat" : "Oynat"}
          </button>

          {frames && frames.length > 1 && (
            <>
              <button
                onClick={() => {
                  setPlaying(false);
                  setFrameIndex((i) => Math.max(0, i - 1));
                }}
                aria-label="Önceki kare"
                className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-control)] p-1.5 text-[var(--fg-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--fg-primary)]"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <button
                onClick={() => {
                  setPlaying(false);
                  setFrameIndex((i) => Math.min(frames.length - 1, i + 1));
                }}
                aria-label="Sonraki kare"
                className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-control)] p-1.5 text-[var(--fg-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--fg-primary)]"
              >
                <ChevronRight className="h-4 w-4" />
              </button>

              <div className="flex items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-control)] p-0.5">
                {[0.25, 0.5, 1, 2].map((s) => (
                  <button
                    key={s}
                    onClick={() => setSpeed(s)}
                    className={`tabular rounded-md px-2 py-1 text-xs font-medium transition ${
                      speed === s
                        ? "bg-[var(--accent-ember)] text-white"
                        : "text-[var(--fg-secondary)] hover:text-[var(--fg-primary)]"
                    }`}
                  >
                    {s}x
                  </button>
                ))}
              </div>
            </>
          )}

          <button
            onClick={() => setAutoOrbit((v) => !v)}
            className={`ml-auto inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
              autoOrbit
                ? "border-orange-500/45 bg-[var(--accent-ember-tint)] text-orange-200"
                : "border-[var(--border-subtle)] bg-[var(--bg-control)] text-[var(--fg-secondary)] hover:text-[var(--fg-primary)]"
            }`}
          >
            <RotateCw className="h-3.5 w-3.5" /> Otomatik Kamera Dönüşü
          </button>
        </div>
      </div>
    </div>
  );
}
