import { useEffect, useMemo, useState } from "react";
import { ChevronDown, RotateCcw, ShieldCheck, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { api, CleanupKind, CleanupReport, fmtBytes } from "@/api";
import { ApiUnavailable, EmptyState } from "@/components/analytics/common";
import { useFetch } from "@/components/analytics/useFetch";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { activeJob, useJobs } from "@/lib/jobs";
import { cn } from "@/lib/utils";

const PROTECTED = new Set(["compare"]);   // model comparison page: never bulk-cleaned

/** Generated-file cleanup for a project/episode or a series folder: unused files → .trash → restore or empty. */
export function CleanupPanel({ kind, id }: { kind: CleanupKind; id: string }) {
  const report = useFetch(() => api.cleanupReport(kind, id), [kind, id]);
  const busyJob = activeJob(useJobs(id));
  const [cats, setCats] = useState<Set<string>>(new Set());
  const [paths, setPaths] = useState<Set<string>>(new Set());
  const [working, setWorking] = useState(false);
  const r = report.data;

  // preselect temp renders; drop selections that no longer have unused files
  useEffect(() => {
    if (!r) return;
    setCats((prev) => {
      const ok = new Set(r.groups.filter((g) => g.unused_bytes > 0 && !PROTECTED.has(g.category)).map((g) => g.category));
      const next = new Set([...prev].filter((c) => ok.has(c)));
      if (!prev.size && ok.has("render")) next.add("render");
      return next;
    });
    setPaths(new Set());
  }, [r]);

  const unusedFiles = useMemo(() => (r?.groups ?? []).filter((g) => !PROTECTED.has(g.category))
    .map((g) => ({ category: g.category, files: g.files.filter((f) => !f.referenced) })).filter((g) => g.files.length), [r]);
  const selBytes = r?.groups.filter((g) => cats.has(g.category)).reduce((n, g) => n + g.unused_bytes, 0) ?? 0;
  const pathBytes = unusedFiles.flatMap((g) => g.files).filter((f) => paths.has(f.path)).reduce((n, f) => n + f.size, 0);
  const disabled = working || !!busyJob;

  const act = async (fn: () => Promise<CleanupReport>, msg: (before: CleanupReport, after: CleanupReport) => string) => {
    if (!r) return;
    setWorking(true);
    try {
      const after = await fn();
      report.setData(after);
      toast.success(msg(r, after));
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setWorking(false);
    }
  };
  const moveCats = () => act(() => api.cleanup(kind, id, { categories: [...cats] }),
    (b, a) => `Moved ${fmtBytes(Math.max(0, a.trash_bytes - b.trash_bytes))} to trash`);
  const movePaths = () => act(() => api.cleanup(kind, id, { paths: [...paths] }),
    (b, a) => `Moved ${fmtBytes(Math.max(0, a.trash_bytes - b.trash_bytes))} to trash`);
  const restore = () => act(() => api.restoreTrash(kind, id), () => "Trash restored");
  const empty = () => act(() => api.emptyTrash(kind, id), (b) => `Deleted ${fmtBytes(b.trash_bytes)} permanently`);

  const toggle = <T,>(set: Set<T>, v: T, on: boolean) => { const n = new Set(set); if (on) n.add(v); else n.delete(v); return n; };

  if (report.error && !r) return <ApiUnavailable error={report.error} what="Cleanup" />;
  if (!r) return <Skeleton className="h-40 w-full" />;
  if (!r.groups.length && !r.trash_bytes) return <EmptyState>No generated files here yet.</EmptyState>;

  return (
    <div className="space-y-3">
      {busyJob && <div className="text-xs text-warning">A job is running for this {kind === "series" ? "series" : "episode"}; cleanup is paused.</div>}
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="w-8" /><TableHead>Folder</TableHead>
            <TableHead className="text-right">Files</TableHead><TableHead className="text-right">Size</TableHead><TableHead className="text-right">Unused</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {r.groups.map((g) => {
            const prot = PROTECTED.has(g.category);
            const can = !prot && g.unused_bytes > 0;
            return (
              <TableRow key={g.category} className={cn(!can && "text-muted-foreground")}>
                <TableCell>
                  <Checkbox checked={cats.has(g.category)} disabled={!can || disabled} aria-label={`Select ${g.category}`}
                    onCheckedChange={(v) => setCats(toggle(cats, g.category, v === true))} />
                </TableCell>
                <TableCell className="font-medium">
                  <span className="font-mono text-xs">{g.category}/</span>
                  {prot && <Badge variant="outline" className="ml-2 text-[10px]"><ShieldCheck />protected</Badge>}
                </TableCell>
                <TableCell className="text-right tabular-nums">{g.files.length}</TableCell>
                <TableCell className="text-right tabular-nums">{fmtBytes(g.bytes)}</TableCell>
                <TableCell className={cn("text-right tabular-nums", can && "font-medium text-warning")}>{g.unused_bytes ? fmtBytes(g.unused_bytes) : "—"}</TableCell>
              </TableRow>
            );
          })}
        </TableBody>
        <TableFooter>
          <TableRow>
            <TableCell /><TableCell>Total</TableCell><TableCell />
            <TableCell className="text-right tabular-nums">{fmtBytes(r.total_bytes)}</TableCell>
            <TableCell className="text-right tabular-nums">{fmtBytes(r.unused_bytes)}</TableCell>
          </TableRow>
        </TableFooter>
      </Table>

      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={moveCats} disabled={disabled || !cats.size || !selBytes}>
          <Trash2 />Move unused to trash{selBytes ? ` (${fmtBytes(selBytes)})` : ""}
        </Button>
        <span className="text-xs text-muted-foreground">Only files not referenced by the project are moved. You can restore them.</span>
      </div>

      {!!unusedFiles.length && (
        <Collapsible>
          <CollapsibleTrigger asChild>
            <Button variant="ghost" size="sm" className="group px-2"><ChevronDown className="transition-transform group-data-[state=open]:rotate-180" />Choose individual files</Button>
          </CollapsibleTrigger>
          <CollapsibleContent className="space-y-2 pt-2">
            <ScrollArea className="h-64 rounded-md border">
              <div className="space-y-3 p-3">
                {unusedFiles.map((g) => (
                  <div key={g.category} className="space-y-1">
                    <div className="text-xs font-medium text-muted-foreground">{g.category}/</div>
                    {g.files.map((f) => (
                      <label key={f.path} className="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-xs hover:bg-accent/50">
                        <Checkbox checked={paths.has(f.path)} disabled={disabled} onCheckedChange={(v) => setPaths(toggle(paths, f.path, v === true))} />
                        <span className="min-w-0 flex-1 truncate font-mono">{f.path}</span>
                        <span className="shrink-0 text-muted-foreground tabular-nums">{fmtBytes(f.size)}</span>
                      </label>
                    ))}
                  </div>
                ))}
              </div>
            </ScrollArea>
            <Button variant="outline" size="sm" onClick={movePaths} disabled={disabled || !paths.size}>
              <Trash2 />Move {paths.size || ""} selected{pathBytes ? ` (${fmtBytes(pathBytes)})` : ""}
            </Button>
          </CollapsibleContent>
        </Collapsible>
      )}

      {r.trash_bytes > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-dashed p-3">
          <div className="mr-auto text-sm">Trash: <span className="font-medium tabular-nums">{fmtBytes(r.trash_bytes)}</span></div>
          <Button variant="outline" size="sm" onClick={restore} disabled={disabled}><RotateCcw />Restore trash</Button>
          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button variant="destructive" size="sm" disabled={disabled}><Trash2 />Empty trash</Button>
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Empty trash permanently?</AlertDialogTitle>
                <AlertDialogDescription>
                  {fmtBytes(r.trash_bytes)} of moved files will be deleted for good. This can't be undone.
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Cancel</AlertDialogCancel>
                <AlertDialogAction onClick={empty} className="bg-destructive text-white hover:bg-destructive/90">Delete permanently</AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </div>
      )}
    </div>
  );
}
