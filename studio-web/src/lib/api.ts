import type { Overview, RunDetail, Scene3DDetail } from "./types";

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) throw new Error(await res.text());
  return res.json() as Promise<T>;
}

export const studioApi = {
  overview: () => fetchJson<Overview>("/api/overview"),
  scene: (id: string) => fetchJson<Scene3DDetail>(`/api/scenes3d/${encodeURIComponent(id)}`),
  run: (id: string) => fetchJson<RunDetail>(`/api/runs/${encodeURIComponent(id)}`),
  preview3d: (source: string, title = "Canlı Studio 3D") =>
    fetchJson<{ scene_id: string }>("/api/actions/preview3d", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source, title }),
    }),
};
