import { useMemo } from "react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, XAxis, YAxis } from "recharts";
import { AnalyticsSummary, DailyStat, fmtSeconds, ModelStat, StageStat } from "@/api";
import { videoModeInfo } from "@/lib/videoModes";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  ChartConfig, ChartContainer, ChartLegend, ChartLegendContent, ChartTooltip, ChartTooltipContent,
} from "@/components/ui/chart";
import { cn } from "@/lib/utils";
import { EmptyState } from "./common";

// Single-series charts use one theme hue; status colors only where the color means "bad".
const ROW = 30;   // px per bar row in horizontal bar charts
const AXIS = 28;  // x-axis band

const secTick = (v: number) => (v >= 3600 ? `${+(v / 3600).toFixed(1)}h` : v >= 120 ? `${+(v / 60).toFixed(1)}m` : `${+v.toFixed(1)}s`);
const dayTick = (d: string) => {
  const t = new Date(`${d}T00:00:00`);
  return isNaN(+t) ? d : t.toLocaleDateString(undefined, { month: "short", day: "numeric" });
};
const modelLabel = (m: string) => videoModeInfo(m)?.label ?? m;
const shortModel = (m: string) => m.replace(/\.(safetensors|gguf|ckpt)$/i, "").replace(/^kokoro:/, "");

function ChartCard({ title, description, children, className }:
  { title: string; description?: string; children: React.ReactNode; className?: string }) {
  return (
    <Card className={cn("min-w-0", className)}>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        {description && <CardDescription>{description}</CardDescription>}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}

const secondsFormatter = (label: string) => (value: unknown) => (
  <div className="flex w-full items-center justify-between gap-4">
    <span className="text-muted-foreground">{label}</span>
    <span className="font-mono font-medium tabular-nums">{fmtSeconds(Number(value))}</span>
  </div>
);

/** Horizontal bars: label on the left, seconds on the x axis. */
function SecondsBars({ data, labelKey, valueKey, label, color, labelWidth = 84 }:
  { data: Record<string, unknown>[]; labelKey: string; valueKey: string; label: string; color: string; labelWidth?: number }) {
  const maxChars = Math.floor(labelWidth / 6.2);
  const config = { [valueKey]: { label, color } } satisfies ChartConfig;
  return (
    <ChartContainer config={config} className="aspect-auto w-full" style={{ height: data.length * ROW + AXIS }}>
      <BarChart data={data} layout="vertical" margin={{ left: 0, right: 12, top: 0, bottom: 0 }}>
        <CartesianGrid horizontal={false} />
        <XAxis type="number" tickFormatter={secTick} tickLine={false} axisLine={false} fontSize={11} />
        <YAxis type="category" dataKey={labelKey} width={labelWidth} tickLine={false} axisLine={false} fontSize={11}
          tickFormatter={(v: string) => (v.length > maxChars ? `${v.slice(0, maxChars - 1)}…` : v)} />
        <ChartTooltip cursor={false} content={<ChartTooltipContent hideIndicator formatter={secondsFormatter(label)} />} />
        <Bar isAnimationActive={false} dataKey={valueKey} fill={`var(--color-${valueKey})`} radius={[0, 4, 4, 0]} maxBarSize={20} />
      </BarChart>
    </ChartContainer>
  );
}

export function StageChart({ data }: { data: StageStat[] }) {
  const rows = useMemo(() => [...data].filter((s) => s.seconds > 0).sort((a, b) => b.seconds - a.seconds), [data]);
  return (
    <ChartCard title="Compute time by stage" description="Total seconds spent per pipeline stage">
      {rows.length ? <SecondsBars data={rows as unknown as Record<string, unknown>[]} labelKey="stage" valueKey="seconds"
        label="Compute time" color="var(--chart-1)" />
        : <EmptyState>No timed steps in this period yet. Run a stage to start collecting data.</EmptyState>}
    </ChartCard>
  );
}

const STAGE_ORDER = ["clips", "keyframes", "portraits", "cover", "voices", "script", "series_outline", "qc", "assemble", "publish", "package"];

/** Small multiples: one bar chart per stage, comparing models within that stage (clips first). */
export function ModelChart({ data }: { data: ModelStat[] }) {
  const groups = useMemo(() => {
    const by = new Map<string, (ModelStat & { name: string })[]>();
    for (const m of data) {
      if (!m.count) continue;
      const list = by.get(m.stage) ?? [];
      list.push({ ...m, name: m.stage === "clips" ? modelLabel(m.model) : shortModel(m.model) });
      by.set(m.stage, list);
    }
    const rank = (s: string) => { const i = STAGE_ORDER.indexOf(s); return i < 0 ? 99 : i; };
    return [...by.entries()].sort((a, b) => rank(a[0]) - rank(b[0]))
      .map(([stage, list]) => ({ stage, list: list.sort((a, b) => b.avg_s - a.avg_s) }));
  }, [data]);
  return (
    <ChartCard title="Average seconds per item, by model" description="Compare models within each stage (e.g. one clip per video model)"
      className="lg:col-span-2">
      {groups.length ? (
        <div className="grid gap-x-8 gap-y-5 md:grid-cols-2">
          {groups.map(({ stage, list }) => (
            <div key={stage} className="min-w-0 space-y-1.5">
              <div className="flex items-baseline justify-between gap-2 text-sm">
                <span className="font-medium capitalize">{stage.replace("_", " ")}</span>
                <span className="text-xs text-muted-foreground">{list.reduce((n, m) => n + m.count, 0)} items</span>
              </div>
              <SecondsBars data={list as unknown as Record<string, unknown>[]} labelKey="name" valueKey="avg_s"
                label="Avg per item" color={stage === "clips" ? "var(--chart-1)" : "var(--chart-2)"} labelWidth={132} />
            </div>
          ))}
        </div>
      ) : <EmptyState>No model timings yet.</EmptyState>}
    </ChartCard>
  );
}

const dailyJobsConfig = {
  ok: { label: "Finished", color: "var(--chart-2)" },
  errors: { label: "Errors", color: "var(--destructive)" },
} satisfies ChartConfig;
const dailyTimeConfig = { run_s: { label: "Run time", color: "var(--chart-1)" } } satisfies ChartConfig;

/** Two charts (never a dual axis): jobs per day (stacked ok/errors) and run time per day. */
export function DailyCharts({ data }: { data: DailyStat[] }) {
  const rows = useMemo(() => data.map((d) => ({ ...d, ok: Math.max(0, d.jobs - d.errors) })), [data]);
  const empty = !rows.some((d) => d.jobs || d.run_s);
  return (
    <ChartCard title="Daily activity" description="Jobs per day and GPU run time per day" className="lg:col-span-2">
      {empty ? <EmptyState>No jobs in this period.</EmptyState> : (
        <div className="grid gap-6 md:grid-cols-2">
          <div className="min-w-0">
            <div className="mb-1 text-xs text-muted-foreground">Jobs</div>
            <ChartContainer config={dailyJobsConfig} className="aspect-auto h-52 w-full">
              <BarChart data={rows} margin={{ left: -20, right: 4, top: 4 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="date" tickFormatter={dayTick} tickLine={false} axisLine={false} minTickGap={16} fontSize={11} />
                <YAxis allowDecimals={false} tickLine={false} axisLine={false} fontSize={11} width={44} />
                <ChartTooltip cursor={false} content={<ChartTooltipContent labelFormatter={(_, p) => dayTick(String(p?.[0]?.payload?.date ?? ""))} />} />
                <ChartLegend content={<ChartLegendContent />} />
                <Bar isAnimationActive={false} dataKey="ok" stackId="j" fill="var(--color-ok)" maxBarSize={20} />
                <Bar isAnimationActive={false} dataKey="errors" stackId="j" fill="var(--color-errors)" radius={[4, 4, 0, 0]} maxBarSize={20} />
              </BarChart>
            </ChartContainer>
          </div>
          <div className="min-w-0">
            <div className="mb-1 text-xs text-muted-foreground">Run time</div>
            <ChartContainer config={dailyTimeConfig} className="aspect-auto h-52 w-full">
              <AreaChart data={rows} margin={{ left: -8, right: 4, top: 4 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="date" tickFormatter={dayTick} tickLine={false} axisLine={false} minTickGap={16} fontSize={11} />
                <YAxis tickFormatter={secTick} tickLine={false} axisLine={false} fontSize={11} width={44} />
                <ChartTooltip content={<ChartTooltipContent indicator="line"
                  labelFormatter={(_, p) => dayTick(String(p?.[0]?.payload?.date ?? ""))} formatter={secondsFormatter("Run time")} />} />
                <Area isAnimationActive={false} dataKey="run_s" type="monotone" stroke="var(--color-run_s)" strokeWidth={2} fill="var(--color-run_s)" fillOpacity={0.12}
                  dot={rows.length === 1 ? { r: 4 } : false} activeDot={{ r: 4 }} />
              </AreaChart>
            </ChartContainer>
          </div>
        </div>
      )}
    </ChartCard>
  );
}

const qcConfig = {
  ok: { label: "Passed", color: "var(--chart-2)" },
  low: { label: "Below QC minimum", color: "var(--warning)" },
} satisfies ChartConfig;

/** Keyframe QC score histogram 1–10; scores below the QC minimum are flagged in the warning color. */
export function QcChart({ data, min = 6 }: { data: AnalyticsSummary["qc"]; min?: number }) {
  const rows = useMemo(() => Array.from({ length: 10 }, (_, i) => {
    const score = i + 1;
    const count = data.filter((q) => Math.round(q.score) === score).reduce((n, q) => n + q.count, 0);
    return { score: String(score), ok: score >= min ? count : 0, low: score < min ? count : 0 };
  }), [data, min]);
  const total = rows.reduce((n, r) => n + r.ok + r.low, 0);
  return (
    <ChartCard title="Keyframe QC scores" description={total ? `${total} keyframes rated by the vision model` : "Vision model rating, 1–10"}>
      {total ? (
        <ChartContainer config={qcConfig} className="aspect-auto h-56 w-full">
          <BarChart data={rows} margin={{ left: -20, right: 4, top: 4 }}>
            <CartesianGrid vertical={false} />
            <XAxis dataKey="score" tickLine={false} axisLine={false} fontSize={11} />
            <YAxis allowDecimals={false} tickLine={false} axisLine={false} fontSize={11} width={44} />
            <ChartTooltip cursor={false} content={<ChartTooltipContent labelFormatter={(v) => `Score ${v}`} />} />
            <ChartLegend content={<ChartLegendContent />} />
            <Bar isAnimationActive={false} dataKey="low" stackId="q" fill="var(--color-low)" radius={[4, 4, 0, 0]} maxBarSize={24} />
            <Bar isAnimationActive={false} dataKey="ok" stackId="q" fill="var(--color-ok)" radius={[4, 4, 0, 0]} maxBarSize={24} />
          </BarChart>
        </ChartContainer>
      ) : <EmptyState>No QC scores yet. Keyframes get rated when QC is on.</EmptyState>}
    </ChartCard>
  );
}
