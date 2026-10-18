import { useMemo, useState } from "react";
import { RefreshCw } from "lucide-react";
import { api } from "@/api";
import { ApiUnavailable } from "@/components/analytics/common";
import { DailyCharts, ModelChart, QcChart, StageChart } from "@/components/analytics/Charts";
import { InventoryTable } from "@/components/analytics/InventoryTable";
import { KpiTiles } from "@/components/analytics/KpiTiles";
import { LogsViewer } from "@/components/analytics/LogsViewer";
import { ModelsCard } from "@/components/analytics/ModelsCard";
import { ownerHref, ProjectsTable } from "@/components/analytics/ProjectsTable";
import { ErrorsList, RecentJobs } from "@/components/analytics/RecentJobs";
import { SystemCard } from "@/components/analytics/SystemCard";
import { useFetch, useInterval } from "@/components/analytics/useFetch";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectSeparator, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { useJobEvents } from "@/lib/jobs";
import { cn } from "@/lib/utils";

type Period = "7" | "30" | "all";
const TABS = [["overview", "Overview"], ["projects", "Projects"], ["system", "System"], ["logs", "Logs"]] as const;

function load<T extends string>(key: string, allowed: readonly T[], fallback: T): T {
  try { const v = localStorage.getItem(key) as T | null; return v && allowed.includes(v) ? v : fallback; } catch { return fallback; }
}
function save(key: string, v: string) { try { localStorage.setItem(key, v); } catch { /* private mode */ } }

export default function AnalyticsPage() {
  const [scope, setScope] = useState("all");   // all | s:<sid> | p:<pid>
  const [period, setPeriod] = useState<Period>(() => load<Period>("analytics.period", ["7", "30", "all"], "30"));
  const [tab, setTab] = useState(() => load<string>("analytics.tab", TABS.map((t) => t[0]), "overview"));

  const series = useFetch(() => api.seriesList(), []);
  const projects = useFetch(() => api.projects(), []);
  const filter = useMemo(() => ({
    series_id: scope.startsWith("s:") ? scope.slice(2) : undefined,
    project_id: scope.startsWith("p:") ? scope.slice(2) : undefined,
    days: period === "all" ? undefined : +period,
  }), [scope, period]);
  const summary = useFetch(() => api.analytics(filter), [filter]);
  const inventory = useFetch(() => api.inventory(), []);
  const models = useFetch(() => api.models(), []);
  const system = useFetch(() => api.system(), []);
  const [sysAt, setSysAt] = useState<Date>();
  useInterval(() => { void system.reload().then(() => setSysAt(new Date())); }, 10000, tab === "system");

  // a finished job changes the numbers
  useJobEvents((j) => j.status !== "running", () => { void summary.reload(); void inventory.reload(); });

  const seriesTitles = useMemo(
    () => Object.fromEntries((series.data ?? []).map((s) => [s.id, s.title || s.premise.slice(0, 40)])), [series.data]);
  const titleOf = useMemo(() => {
    const t: Record<string, string> = { ...seriesTitles };
    for (const p of projects.data ?? []) t[p.id] = p.story?.title || p.premise.slice(0, 40);
    for (const p of summary.data?.projects ?? []) if (p.title) t[p.project_id] = p.title;
    return (id?: string | null) => (id ? t[id] ?? id : "—");
  }, [seriesTitles, projects.data, summary.data]);
  const hrefOf = (id: string) => ownerHref(seriesTitles, id);

  const refresh = () => {
    void summary.reload(); void inventory.reload(); void models.reload(); void series.reload();
    void system.reload().then(() => setSysAt(new Date()));
  };
  const busy = summary.loading || inventory.loading || system.loading;
  const s = summary.data;

  return (
    <div className="space-y-4">
      <PageHeader title="Analytics" description="Models used, time taken, inventory and logs"
        actions={<Button variant="outline" onClick={refresh}><RefreshCw className={cn(busy && "animate-spin")} />Refresh</Button>} />

      <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
        <Select value={scope} onValueChange={setScope}>
          <SelectTrigger className="w-full sm:w-72" aria-label="Scope"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All series &amp; dramas</SelectItem>
            {!!series.data?.length && <>
              <SelectSeparator />
              <SelectGroup>
                <SelectLabel>Series</SelectLabel>
                {series.data.map((x) => <SelectItem key={x.id} value={`s:${x.id}`}>{seriesTitles[x.id]}</SelectItem>)}
              </SelectGroup>
            </>}
            {!!projects.data?.length && <>
              <SelectSeparator />
              <SelectGroup>
                <SelectLabel>Standalone dramas</SelectLabel>
                {projects.data.filter((p) => !p.series_id).map((p) => (
                  <SelectItem key={p.id} value={`p:${p.id}`}>{titleOf(p.id)}</SelectItem>
                ))}
              </SelectGroup>
            </>}
          </SelectContent>
        </Select>
        <ToggleGroup type="single" variant="outline" value={period} className="w-full sm:w-auto"
          onValueChange={(v) => { if (v) { setPeriod(v as Period); save("analytics.period", v); } }}>
          <ToggleGroupItem value="7" className="flex-1 sm:flex-none">7 days</ToggleGroupItem>
          <ToggleGroupItem value="30" className="flex-1 sm:flex-none">30 days</ToggleGroupItem>
          <ToggleGroupItem value="all" className="flex-1 sm:flex-none">All time</ToggleGroupItem>
        </ToggleGroup>
      </div>

      <Tabs value={tab} onValueChange={(v) => { setTab(v); save("analytics.tab", v); }}>
        <TabsList className="grid w-full grid-cols-4 sm:inline-flex sm:w-fit">
          {TABS.map(([k, label]) => <TabsTrigger key={k} value={k}>{label}</TabsTrigger>)}
        </TabsList>

        <TabsContent value="overview" className="mt-2 space-y-4">
          {summary.error && !s ? <ApiUnavailable error={summary.error} /> : !s ? <OverviewSkeleton /> : (
            <div className={cn("space-y-4 transition-opacity", summary.loading && "opacity-60")}>
              <KpiTiles data={s} />
              <div className="grid gap-4 lg:grid-cols-2">
                <ModelChart data={s.by_model} />
                <StageChart data={s.by_stage} />
                <QcChart data={s.qc} />
                <DailyCharts data={s.daily} />
              </div>
              <div className="grid gap-4 lg:grid-cols-2">
                <RecentJobs rows={s.recent_jobs} titleOf={titleOf} hrefOf={hrefOf} />
                <ErrorsList rows={s.errors} titleOf={titleOf} hrefOf={hrefOf} />
              </div>
            </div>
          )}
        </TabsContent>

        <TabsContent value="projects" className="mt-2 space-y-4">
          {summary.error && !s ? <ApiUnavailable error={summary.error} />
            : !s ? <Skeleton className="h-48 w-full" /> : <ProjectsTable rows={s.projects} seriesTitles={seriesTitles} />}
          <InventoryTable rows={inventory.data} error={inventory.error} seriesTitles={seriesTitles} />
        </TabsContent>

        <TabsContent value="system" className="mt-2 space-y-4">
          <SystemCard data={system.data} error={system.error} updated={sysAt} hrefFor={hrefOf} />
          <ModelsCard data={models.data} error={models.error} />
        </TabsContent>

        <TabsContent value="logs" className="mt-2">
          <LogsViewer />
        </TabsContent>
      </Tabs>
    </div>
  );
}

function OverviewSkeleton() {
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        {Array.from({ length: 5 }, (_, i) => <Skeleton key={i} className="h-20" />)}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Skeleton className="h-72 lg:col-span-2" /><Skeleton className="h-64" /><Skeleton className="h-64" />
      </div>
    </div>
  );
}
