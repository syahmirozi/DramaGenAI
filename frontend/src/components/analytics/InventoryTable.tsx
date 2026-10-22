import { fmtBytes, fmtSeconds, InventoryRow } from "@/api";
import { videoModeInfo } from "@/lib/videoModes";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn } from "@/lib/utils";
import { ApiUnavailable, EmptyState } from "./common";
import { ownerHref, seriesLabel } from "./ProjectsTable";

const modeLabel = (m: string) => videoModeInfo(m)?.label ?? m;

function Clips({ by }: { by: Record<string, number> }) {
  const e = Object.entries(by).filter(([, n]) => n > 0);
  if (!e.length) return <span className="text-muted-foreground">no clips</span>;
  return (
    <div className="flex flex-wrap gap-1">
      {e.map(([m, n]) => <Badge key={m} variant="secondary" className="text-[10px]">{modeLabel(m)} · {n}</Badge>)}
    </div>
  );
}

const qcCls = (q?: number | null, min = 6) => (q == null ? "text-muted-foreground" : q < min ? "text-warning" : "");

/** What exists on disk for every project/episode. */
export function InventoryTable({ rows, error, seriesTitles }:
  { rows?: InventoryRow[]; error?: Error; seriesTitles: Record<string, string> }) {
  const total = rows?.reduce((n, r) => n + r.disk_bytes, 0) ?? 0;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Inventory</CardTitle>
        <CardDescription>
          Generated assets per drama and episode{rows?.length ? ` · ${rows.length} projects · ${fmtBytes(total)}` : ""}
        </CardDescription>
      </CardHeader>
      <CardContent>
        {error && !rows ? <ApiUnavailable error={error} /> : !rows ? <Skeleton className="h-40 w-full" />
          : !rows.length ? <EmptyState>No projects yet.</EmptyState> : <>
          <div className="space-y-2 md:hidden">
            {rows.map((r) => (
              <a key={r.project_id} href={ownerHref(seriesTitles, r.project_id)}
                className="block space-y-2 rounded-lg border p-3 transition-colors hover:bg-accent/50">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="truncate font-medium">{r.title || r.project_id}</div>
                    <div className="truncate text-xs text-muted-foreground">{seriesLabel(seriesTitles, r.series_id, r.episode_number)} · {modeLabel(r.video_mode)}</div>
                  </div>
                  <div className="shrink-0 text-right text-sm tabular-nums">{fmtBytes(r.disk_bytes)}</div>
                </div>
                <div className="grid grid-cols-4 gap-2 text-center text-xs">
                  {[["Shots", r.shots], ["Keys", r.keyframes], ["Voices", r.voices], ["Outputs", r.outputs]].map(([k, v]) => (
                    <div key={k} className="rounded-md bg-muted/50 py-1"><div className="font-semibold">{v}</div><div className="text-muted-foreground">{k}</div></div>
                  ))}
                </div>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
                  <span>QC <span className={qcCls(r.qc_avg)}>{r.qc_avg?.toFixed(1) ?? "—"}</span></span>
                  <span>{r.duration_s ? fmtSeconds(r.duration_s) : "no output"}</span>
                  <Clips by={r.clips_by_model} />
                </div>
              </a>
            ))}
          </div>
          <div className="hidden md:block">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Title</TableHead><TableHead>Mode</TableHead>
                  <TableHead className="text-right">Shots</TableHead><TableHead className="text-right">Keyframes</TableHead>
                  <TableHead>Clips</TableHead><TableHead className="text-right">Voices</TableHead>
                  <TableHead className="text-right">Outputs</TableHead><TableHead className="text-right">QC avg</TableHead>
                  <TableHead className="text-right">Length</TableHead><TableHead className="text-right">Disk</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((r) => (
                  <TableRow key={r.project_id}>
                    <TableCell className="max-w-56">
                      <a className="block truncate font-medium hover:text-primary hover:underline" href={ownerHref(seriesTitles, r.project_id)}>{r.title || r.project_id}</a>
                      <div className="truncate text-xs text-muted-foreground">{seriesLabel(seriesTitles, r.series_id, r.episode_number)}</div>
                    </TableCell>
                    <TableCell className="text-muted-foreground">{modeLabel(r.video_mode)}</TableCell>
                    <TableCell className="text-right tabular-nums">{r.shots}</TableCell>
                    <TableCell className={cn("text-right tabular-nums", r.keyframes < r.shots && "text-warning")}>{r.keyframes}</TableCell>
                    <TableCell className="max-w-52 whitespace-normal"><Clips by={r.clips_by_model} /></TableCell>
                    <TableCell className="text-right tabular-nums">{r.voices}</TableCell>
                    <TableCell className="text-right tabular-nums">{r.outputs}</TableCell>
                    <TableCell className={cn("text-right tabular-nums", qcCls(r.qc_avg))}>{r.qc_avg?.toFixed(1) ?? "—"}</TableCell>
                    <TableCell className="text-right tabular-nums">{r.duration_s ? fmtSeconds(r.duration_s) : "—"}</TableCell>
                    <TableCell className="text-right tabular-nums">{fmtBytes(r.disk_bytes)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
              <TableFooter>
                <TableRow>
                  <TableCell colSpan={9}>Total</TableCell>
                  <TableCell className="text-right tabular-nums">{fmtBytes(total)}</TableCell>
                </TableRow>
              </TableFooter>
            </Table>
          </div>
        </>}
      </CardContent>
    </Card>
  );
}
