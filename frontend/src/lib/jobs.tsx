import { createContext, ReactNode, useContext, useEffect, useRef, useState } from "react";
import { api, Job } from "@/api";

type Listener = (job: Job) => void;
interface JobsCtx { jobs: Record<string, Job>; subscribe: (fn: Listener) => () => void }

const Ctx = createContext<JobsCtx>({ jobs: {}, subscribe: () => () => {} });

/** Live job map from /ws/jobs, seeded from /api/jobs; reconnects on drop. */
export function JobsProvider({ children }: { children: ReactNode }) {
  const [jobs, setJobs] = useState<Record<string, Job>>({});
  const listeners = useRef(new Set<Listener>());

  useEffect(() => {
    let ws: WebSocket | null = null;
    let closed = false;
    let retry: number | undefined;
    api.jobs().then((list) => setJobs(Object.fromEntries(list.map((j) => [j.id, j])))).catch(() => {});
    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${location.host}/ws/jobs`);
      ws.onmessage = (e) => {
        const job: Job = JSON.parse(e.data);
        setJobs((prev) => ({ ...prev, [job.id]: job }));
        listeners.current.forEach((fn) => fn(job));
      };
      ws.onclose = () => { if (!closed) retry = window.setTimeout(connect, 2000); };
    };
    connect();
    return () => { closed = true; window.clearTimeout(retry); ws?.close(); };
  }, []);

  const subscribe = (fn: Listener) => { listeners.current.add(fn); return () => { listeners.current.delete(fn); }; };
  return <Ctx.Provider value={{ jobs, subscribe }}>{children}</Ctx.Provider>;
}

/** Jobs owned by a project/series id (or all jobs), newest first. */
export function useJobs(ownerId?: string | ((id: string) => boolean)): Job[] {
  const { jobs } = useContext(Ctx);
  const match = typeof ownerId === "function" ? ownerId : (id: string) => ownerId == null || id === ownerId;
  return Object.values(jobs).filter((j) => match(j.project_id)).sort((a, b) => b.created_at.localeCompare(a.created_at));
}

export const activeJob = (jobs: Job[]) => jobs.find((j) => j.status === "running" || j.status === "queued");

/**
 * Call `fn` on job events for matching owners: every finish, and running events at most every `throttleMs`
 * (so pages can refetch partial results as they land).
 */
export function useJobEvents(match: (job: Job) => boolean, fn: (job: Job) => void, throttleMs = 3000) {
  const { subscribe } = useContext(Ctx);
  const cb = useRef({ match, fn });
  cb.current = { match, fn };
  const last = useRef(0);
  useEffect(() => subscribe((job) => {
    if (!cb.current.match(job)) return;
    if (job.status === "running" && Date.now() - last.current < throttleMs) return;
    if (job.status === "queued") return;
    last.current = Date.now();
    cb.current.fn(job);
  }), [subscribe, throttleMs]);
}
