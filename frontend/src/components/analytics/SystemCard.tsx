import { ReactNode } from "react";
import { Cpu, HardDrive, ListOrdered, Server } from "lucide-react";
import { fmtBytes, SystemStatus } from "@/api";
import { Badge } from "@/components/ui/badge";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { href } from "@/lib/router";
import { cn } from "@/lib/utils";
import { ApiUnavailable } from "./common";

function Up({ ok, label }: { ok: boolean; label: string }) {
  return (
    <Badge variant="outline" className={cn("border-transparent", ok ? "bg-success/15 text-success" : "bg-destructive/15 text-destructive")}>
      <span className={cn("size-1.5 rounded-full", ok ? "bg-success" : "bg-destructive")} />{label} {ok ? "up" : "down"}
    </Badge>
  );
}

/** Usage meter: fill shifts to warning/destructive as it fills up. */
function Meter({ label, used, total }: { label: string; used?: number; total?: number }) {
  if (!total || used == null) {
    return <div className="space-y-1"><div className="text-xs text-muted-foreground">{label}</div><div className="text-sm text-muted-foreground">unknown</div></div>;
  }
  const pct = Math.min(100, Math.max(0, (used / total) * 100));
  const tone = pct >= 90 ? "[&>[data-slot=progress-indicator]]:bg-destructive" : pct >= 75 ? "[&>[data-slot=progress-indicator]]:bg-warning" : "";
  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline justify-between gap-2 text-xs">
        <span className="text-muted-foreground">{label}</span>
        <span className="tabular-nums">{fmtBytes(used)} / {fmtBytes(total)} · {Math.round(pct)}%</span>
      </div>
      <Progress value={pct} className={cn("h-2 bg-muted", tone)} />
    </div>
  );
}

function Section({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <div className="min-w-0 space-y-3 rounded-lg border p-3">
      <div className="flex items-center gap-2 text-sm font-medium [&>svg]:size-4 [&>svg]:text-muted-foreground">{icon}{title}</div>
      {children}
    </div>
  );
}

/** Live service status, GPU/RAM, queue and disk. Parent refreshes it on an interval. */
export function SystemCard({ data, error, updated, hrefFor = (id) => href(`episode/${id}`) }:
  { data?: SystemStatus; error?: Error; updated?: Date; hrefFor?: (id: string) => string }) {
  const c = data?.comfyui;
  return (
    <Card>
      <CardHeader>
        <CardTitle>System</CardTitle>
        <CardDescription>ComfyUI, Ollama, queue and disk · refreshes every 10 s</CardDescription>
        {updated && <CardAction className="text-xs text-muted-foreground tabular-nums">{updated.toLocaleTimeString()}</CardAction>}
      </CardHeader>
      <CardContent>
        {error && !data ? <ApiUnavailable error={error} /> : !data || !c ? <Skeleton className="h-64 w-full" /> : (
          <div className="grid gap-3 md:grid-cols-2">
            <Section icon={<Cpu />} title="GPU & memory">
              <div className="flex flex-wrap gap-2">
                <Up ok={c.ok} label="ComfyUI" />
                <Up ok={data.ollama.ok} label="Ollama" />
              </div>
              {c.device && <div className="truncate font-mono text-xs text-muted-foreground">{c.device}</div>}
              <Meter label="VRAM" used={c.vram_total != null && c.vram_free != null ? c.vram_total - c.vram_free : undefined} total={c.vram_total} />
              <Meter label="RAM" used={c.ram_total != null && c.ram_free != null ? c.ram_total - c.ram_free : undefined} total={c.ram_total} />
            </Section>
            <Section icon={<Server />} title="Ollama models loaded">
              {data.ollama.loaded.length ? (
                <ul className="space-y-1.5">
                  {data.ollama.loaded.map((m) => (
                    <li key={m.name} className="flex items-center justify-between gap-2 text-sm">
                      <span className="truncate font-mono text-xs">{m.name}</span>
                      <span className="shrink-0 text-xs text-muted-foreground tabular-nums">{fmtBytes(m.size_vram)} VRAM</span>
                    </li>
                  ))}
                </ul>
              ) : <div className="text-sm text-muted-foreground">None loaded (GPU free for ComfyUI).</div>}
            </Section>
            <Section icon={<ListOrdered />} title="Job queue">
              {data.queue.running ? (
                <a href={hrefFor(data.queue.running.project_id)} className="block space-y-1.5 rounded-md bg-muted/50 p-2 hover:bg-muted">
                  <div className="truncate text-sm"><span className="font-medium">{data.queue.running.kind}</span>
                    <span className="text-muted-foreground"> · {data.queue.running.message || data.queue.running.status}</span></div>
                  <Progress value={Math.round(data.queue.running.progress * 100)} className="h-1.5" />
                  <div className="truncate font-mono text-[10px] text-muted-foreground">{data.queue.running.project_id}</div>
                </a>
              ) : <div className="text-sm text-muted-foreground">Idle</div>}
              <div className="text-sm">{data.queue.queued} queued</div>
            </Section>
            <Section icon={<HardDrive />} title="Disk">
              <div className="grid grid-cols-2 gap-2 text-center">
                <div className="rounded-md bg-muted/50 py-2"><div className="font-semibold">{fmtBytes(data.disk.projects_bytes)}</div><div className="text-xs text-muted-foreground">projects</div></div>
                <div className="rounded-md bg-muted/50 py-2"><div className={cn("font-semibold", data.disk.free_bytes < 20 * 1024 ** 3 && "text-warning")}>{fmtBytes(data.disk.free_bytes)}</div><div className="text-xs text-muted-foreground">free</div></div>
              </div>
            </Section>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
