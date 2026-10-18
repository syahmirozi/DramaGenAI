import { ReactNode, useState } from "react";
import { Check, ChevronRight, Info, LoaderCircle, Plus } from "lucide-react";
import { EpisodePlan, EpisodeSummary, Job, SeriesDetail } from "@/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { activeJob } from "@/lib/jobs";
import { href } from "@/lib/router";
import { cn } from "@/lib/utils";
import { CreateEpisodeDialog } from "./CreateEpisodeDialog";
import { modeLabel } from "./shared";

/** Rough completion of an episode's pipeline, 0-100. */
export function episodeProgress(e: EpisodeSummary) {
  if (!e.has_script) return 0;
  const n = Math.max(e.shots, 1);
  const parts = [1, e.keyframes / n, e.voices / n, e.output ? 1 : 0];
  if (e.video_mode !== "kenburns") parts.push(e.clips / n);
  return Math.round((parts.reduce((a, b) => a + b, 0) / parts.length) * 100);
}

export function EpisodesTab({ series, epJobs }: { series: SeriesDetail; epJobs: Job[] }) {
  const [creating, setCreating] = useState<number | null>(null);
  const byNum = new Map(series.episodes.map((e) => [e.number, e]));
  const plans = new Map(series.storyline.map((p) => [p.number, p]));
  const nums = [...new Set([...plans.keys(), ...byNum.keys()])].sort((a, b) => a - b);
  const next = [...plans.keys()].sort((a, b) => a - b).find((n) => !byNum.has(n));

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted-foreground">
          {series.episodes.length} of {series.storyline.length} planned episodes created
        </p>
        {next != null && <Button size="sm" onClick={() => setCreating(next)}><Plus /> Create EP {next}</Button>}
      </div>
      {series.storyline.length < series.episode_count && (
        <Alert>
          <Info />
          <AlertDescription>
            Only {series.storyline.length} of {series.episode_count} episodes are planned. Use "Plan more episodes" in the Story tab.
          </AlertDescription>
        </Alert>
      )}
      <div className="grid gap-3 lg:grid-cols-2">
        {nums.map((n) => {
          const ep = byNum.get(n);
          return (
            <EpisodeRow key={n} n={n} plan={plans.get(n)} ep={ep} onCreate={() => setCreating(n)}
              job={ep && activeJob(epJobs.filter((j) => j.project_id === ep.id))} />
          );
        })}
      </div>
      <CreateEpisodeDialog series={series} number={creating} onClose={() => setCreating(null)} />
    </div>
  );
}

function Step({ ok, children }: { ok: boolean; children: ReactNode }) {
  return (
    <Badge variant={ok ? "secondary" : "outline"} className={ok ? "text-success" : "text-muted-foreground"}>
      {ok && <Check />}{children}
    </Badge>
  );
}

function EpisodeRow({ n, plan, ep, job, onCreate }:
  { n: number; plan?: EpisodePlan; ep?: EpisodeSummary; job?: Job; onCreate: () => void }) {
  const [expanded, setExpanded] = useState(false);
  const canExpand = !!plan && (plan.synopsis.length > 110 || !!plan.cliffhanger);
  const total = ep?.shots ?? 0;
  const pct = ep ? episodeProgress(ep) : 0;
  return (
    <Card className="gap-3 p-4">
      <div className="flex items-start gap-3">
        <div className="flex size-11 shrink-0 flex-col items-center justify-center rounded-lg bg-primary/15 text-primary">
          <span className="text-[10px] leading-none font-semibold uppercase">EP</span>
          <span className="text-lg leading-none font-bold">{n}</span>
        </div>
        <div className="min-w-0 flex-1">
          <div className="leading-tight font-semibold">{ep?.title || plan?.title || `Episode ${n}`}</div>
          {plan?.synopsis && <p className={cn("mt-1 text-sm text-muted-foreground", !expanded && "line-clamp-2")}>{plan.synopsis}</p>}
          {expanded && plan?.cliffhanger && (
            <p className="mt-1 text-sm"><span className="font-medium">Cliffhanger: </span>{plan.cliffhanger}</p>
          )}
          {canExpand && (
            <Button variant="link" size="xs" className="h-auto px-0" onClick={() => setExpanded(!expanded)}>
              {expanded ? "Less" : "More"}
            </Button>
          )}
        </div>
      </div>

      {ep ? (
        <div className="space-y-2">
          <div className="flex flex-wrap gap-1">
            <Step ok={ep.has_script}>Script</Step>
            {ep.has_script && <>
              <Step ok={total > 0 && ep.keyframes === total}>Keyframes {ep.keyframes}/{total}</Step>
              {ep.video_mode !== "kenburns" && <Step ok={total > 0 && ep.clips === total}>Clips {ep.clips}/{total}</Step>}
              <Step ok={total > 0 && ep.voices === total}>Voices {ep.voices}/{total}</Step>
            </>}
            <Step ok={!!ep.output}>Output</Step>
            {ep.publish_final ? <Badge className="bg-success/20 text-success">Published</Badge>
              : ep.ready ? <Badge className="bg-success/20 text-success">Ready</Badge> : null}
            <Badge variant="outline">{modeLabel(ep.video_mode)}</Badge>
          </div>
          <Progress value={pct} className="h-1.5" />
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">{plan ? "Not created yet" : "No storyline entry"}</p>
      )}

      {job && (
        <div className="flex min-w-0 items-center gap-2 text-xs text-primary">
          <LoaderCircle className="size-3.5 shrink-0 animate-spin" />
          <span className="truncate">{job.kind} · {job.message || job.status} ({Math.round(job.progress * 100)}%)</span>
        </div>
      )}

      <div className="flex justify-end">
        {ep ? (
          <Button asChild size="sm" variant="secondary"><a href={href(`episode/${ep.id}`)}>Open <ChevronRight /></a></Button>
        ) : (
          <Button size="sm" variant="outline" disabled={!plan} onClick={onCreate}><Plus /> Create episode</Button>
        )}
      </div>
    </Card>
  );
}
