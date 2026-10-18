import { AnalyticsSummary, fmtSeconds } from "@/api";
import { Stat } from "./common";

export function KpiTiles({ data }: { data: AnalyticsSummary }) {
  const t = data.totals;
  const finished = t.done + t.error + t.cancelled;
  const rate = finished ? Math.round((t.done / finished) * 100) : null;
  const clips = data.by_stage.find((s) => s.stage === "clips");
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
      <Stat label="Jobs" value={t.jobs.toLocaleString()} hint={`${t.steps.toLocaleString()} steps`} />
      <Stat label="Success rate" value={rate == null ? "—" : `${rate}%`} hint={`${t.done} ok · ${t.cancelled} cancelled`} />
      <Stat label="Total compute" value={fmtSeconds(t.run_s)} hint="job run time" />
      <Stat label="Avg clip time" value={clips?.count ? fmtSeconds(clips.avg_s) : "—"} hint={clips?.count ? `${clips.count} clips` : "no clips yet"} />
      <Stat label="Errors" value={t.error.toLocaleString()} hint={t.error ? "see Recent jobs" : "none"}
        className={t.error ? "col-span-2 border-destructive/40 sm:col-span-1" : "col-span-2 sm:col-span-1"} />
    </div>
  );
}
