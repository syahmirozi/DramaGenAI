// Live list of video modes (pan/zoom, local ComfyUI models, inference-server models, cloud models) shared by every picker.
import { useEffect, useSyncExternalStore } from "react";
import { api, VIDEO_MODES, VideoModeInfo } from "@/api";

let modes: VideoModeInfo[] = VIDEO_MODES;
let loading: Promise<void> | null = null;
const listeners = new Set<() => void>();

/** Re-fetch, e.g. after a cloud key or custom model changed in Settings. */
export function refreshVideoModes(): Promise<void> {
  loading = api.videoModels()
    .then((m) => { modes = m; listeners.forEach((l) => l()); })
    .catch(() => { loading = null; });
  return loading;
}

const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };

export function useVideoModes(): VideoModeInfo[] {
  useEffect(() => { if (!loading) refreshVideoModes(); }, []);
  return useSyncExternalStore(subscribe, () => modes);
}

export const videoModeInfo = (key: string) => modes.find((m) => m.key === key);

export const usd = (n: number) => `$${n < 1 ? n.toFixed(2) : n.toFixed(n < 10 ? 2 : 0)}`;

/** One-line hint; cloud models show price per second and whether the key is missing. */
export function modeHint(m: VideoModeInfo): string {
  if (m.kind === "server") return m.available ? m.hint : `${m.hint} · server removed in Settings`;
  if (m.kind !== "cloud") return m.hint;
  const parts = [m.hint, m.usd_per_s != null ? `~${usd(m.usd_per_s)}/s` : ""];
  if (!m.available) parts.push(`needs ${m.provider === "fal" ? "fal.ai key" : "Replicate token"}`);
  return parts.filter(Boolean).join(" · ");
}
