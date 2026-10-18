import { DependencyList, useCallback, useEffect, useRef, useState } from "react";

export interface Fetched<T> {
  data?: T; error?: Error; loading: boolean;
  reload: () => Promise<void>;
  setData: (d: T) => void;
}

/** Load data on mount / deps change; keeps the previous data while refetching (no skeleton flash). */
export function useFetch<T>(fn: () => Promise<T>, deps: DependencyList): Fetched<T> {
  const [state, setState] = useState<{ data?: T; error?: Error; loading: boolean }>({ loading: true });
  const seq = useRef(0);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const reload = useCallback(async () => {
    const n = ++seq.current;
    setState((s) => ({ ...s, loading: true }));
    try {
      const data = await fnRef.current();
      if (n === seq.current) setState({ data, loading: false });
    } catch (e) {
      if (n === seq.current) setState((s) => ({ data: s.data, error: e as Error, loading: false }));
    }
  }, deps);
  useEffect(() => { void reload(); }, [reload]);
  const setData = useCallback((data: T) => setState({ data, loading: false }), []);
  return { ...state, reload, setData };
}

/** Re-run `fn` every `ms` while `on` (and the tab is visible). */
export function useInterval(fn: () => void, ms: number, on = true) {
  const ref = useRef(fn);
  ref.current = fn;
  useEffect(() => {
    if (!on) return;
    const t = window.setInterval(() => { if (!document.hidden) ref.current(); }, ms);
    return () => window.clearInterval(t);
  }, [ms, on]);
}

/** True when the viewport is at least `px` wide. */
export function useMinWidth(px: number) {
  const q = `(min-width: ${px}px)`;
  const [ok, setOk] = useState(() => window.matchMedia(q).matches);
  useEffect(() => {
    const m = window.matchMedia(q);
    const on = () => setOk(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, [q]);
  return ok;
}

export const fmtDate = (iso?: string | null) => {
  if (!iso) return "—";
  const d = new Date(iso);
  return isNaN(+d) ? iso : d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
};

export const fmtAgo = (iso?: string | null) => {
  if (!iso) return "—";
  const s = (Date.now() - +new Date(iso)) / 1000;
  if (isNaN(s)) return iso;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 86400 * 7) return `${Math.floor(s / 86400)} d ago`;
  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
};
