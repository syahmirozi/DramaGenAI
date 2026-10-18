import { useEffect, useRef, useState } from "react";
import { ScrollArea as ScrollAreaPrimitive } from "radix-ui";
import { ArrowDownToLine, RefreshCw, Search } from "lucide-react";
import { api, fmtBytes } from "@/api";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ScrollBar } from "@/components/ui/scroll-area";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";
import { ApiUnavailable, EmptyState } from "./common";
import { fmtAgo, useFetch, useInterval } from "./useFetch";

const LINES = [100, 200, 500, 1000];

const lineCls = (l: string) =>
  /ERROR|Traceback|Exception|CRITICAL/.test(l) ? "text-destructive"
    : /WARNING|WARN\b/.test(l) ? "text-warning"
    : /^\s+(File "|at )/.test(l) ? "text-destructive/80" : "";

/** Tail of a service log with search, auto-refresh and auto-scroll. */
export function LogsViewer() {
  const files = useFetch(() => api.logs(), []);
  const [name, setName] = useState<string>();
  const [lines, setLines] = useState(200);
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [auto, setAuto] = useState(false);
  const [wrap, setWrap] = useState(true);
  const viewport = useRef<HTMLDivElement>(null);
  const stick = useRef(true);   // follow the bottom unless the user scrolled up

  useEffect(() => {
    if (!name && files.data?.length) {
      const pref = files.data.find((f) => /api\.err/.test(f.name)) ?? files.data[0];
      setName(pref.name);
    }
  }, [files.data, name]);
  useEffect(() => { const t = window.setTimeout(() => setQuery(q.trim()), 400); return () => window.clearTimeout(t); }, [q]);

  const log = useFetch(() => (name ? api.log(name, { lines, q: query || undefined }) : Promise.resolve(null)), [name, lines, query]);
  useInterval(() => { void log.reload(); }, 5000, auto && !!name);

  useEffect(() => {
    const v = viewport.current;
    if (v && stick.current) v.scrollTop = v.scrollHeight;
  }, [log.data]);
  useEffect(() => { stick.current = true; }, [name, lines, query]);

  const onScroll = () => {
    const v = viewport.current;
    if (v) stick.current = v.scrollHeight - v.scrollTop - v.clientHeight < 40;
  };
  const toBottom = () => {
    const v = viewport.current;
    if (v) { v.scrollTop = v.scrollHeight; stick.current = true; }
  };

  const file = files.data?.find((f) => f.name === name);
  const rows = log.data?.lines ?? [];

  return (
    <Card>
      <CardHeader>
        <CardTitle>Logs</CardTitle>
        <CardDescription>Service logs (secrets redacted){file ? ` · ${fmtBytes(file.size)} · updated ${fmtAgo(file.modified)}` : ""}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {files.error && !files.data ? <ApiUnavailable error={files.error} /> : !files.data ? <Skeleton className="h-96 w-full" />
          : !files.data.length ? <EmptyState>No log files in logs/.</EmptyState> : <>
          <div className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)_auto]">
            <Select value={name} onValueChange={setName}>
              <SelectTrigger className="w-full" aria-label="Log file"><SelectValue placeholder="Log file" /></SelectTrigger>
              <SelectContent>
                {files.data.map((f) => (
                  <SelectItem key={f.name} value={f.name}>
                    <span className="font-mono text-xs">{f.name}</span>
                    <span className="text-xs text-muted-foreground">{fmtBytes(f.size)}</span>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Select value={String(lines)} onValueChange={(v) => setLines(+v)}>
              <SelectTrigger className="w-full sm:w-32" aria-label="Lines"><SelectValue /></SelectTrigger>
              <SelectContent>{LINES.map((n) => <SelectItem key={n} value={String(n)}>{n} lines</SelectItem>)}</SelectContent>
            </Select>
            <div className="relative">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search (server-side)" className="pl-8" />
            </div>
            <Button variant="outline" onClick={() => void log.reload()} disabled={!name}>
              <RefreshCw className={cn(log.loading && "animate-spin")} />Refresh
            </Button>
          </div>
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
            <div className="flex items-center gap-2"><Switch id="log-auto" checked={auto} onCheckedChange={setAuto} /><Label htmlFor="log-auto">Auto-refresh (5 s)</Label></div>
            <div className="flex items-center gap-2"><Switch id="log-wrap" checked={wrap} onCheckedChange={setWrap} /><Label htmlFor="log-wrap">Wrap lines</Label></div>
            <span className="text-xs text-muted-foreground">{rows.length} lines{query ? ` matching “${query}”` : ""}</span>
            <Button variant="ghost" size="sm" className="ml-auto" onClick={toBottom}><ArrowDownToLine />Bottom</Button>
          </div>
          {log.error && !log.data ? <ApiUnavailable error={log.error} /> : (
            <ScrollAreaPrimitive.Root className="relative h-[60svh] overflow-hidden rounded-lg border bg-muted/30">
              <ScrollAreaPrimitive.Viewport ref={viewport} onScroll={onScroll} className="size-full rounded-[inherit]">
                <div className={cn("p-3 font-mono text-xs leading-relaxed", wrap ? "whitespace-pre-wrap wrap-anywhere" : "whitespace-pre")}>
                  {!log.data && log.loading ? <Skeleton className="h-64 w-full" />
                    : rows.length ? rows.map((l, i) => <div key={i} className={lineCls(l)}>{l || " "}</div>)
                    : <div className="text-muted-foreground">{query ? "No matching lines." : "Log is empty."}</div>}
                </div>
              </ScrollAreaPrimitive.Viewport>
              <ScrollBar />
              {!wrap && <ScrollBar orientation="horizontal" />}
              <ScrollAreaPrimitive.Corner />
            </ScrollAreaPrimitive.Root>
          )}
        </>}
      </CardContent>
    </Card>
  );
}
