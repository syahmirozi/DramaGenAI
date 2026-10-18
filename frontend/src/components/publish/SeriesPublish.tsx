import { useState } from "react";
import { ChevronDown, Clapperboard, Download, Package, Pencil } from "lucide-react";
import { toast } from "sonner";
import { api, fileUrl, fmtBytes, PublishEpisode, seriesFileUrl } from "@/api";
import { ApiUnavailable, EmptyState, Stat } from "@/components/analytics/common";
import { fmtDate, useFetch, useMinWidth } from "@/components/analytics/useFetch";
import { JobBar } from "@/components/JobBar";
import { AspectRatio } from "@/components/ui/aspect-ratio";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Label } from "@/components/ui/label";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { activeJob, useJobEvents, useJobs } from "@/lib/jobs";
import { href } from "@/lib/router";
import { cn } from "@/lib/utils";
import { CheckBadges, worstStatus } from "./Checks";
import { CleanupPanel } from "./CleanupPanel";
import { EpisodeEditor, projectTitle } from "./EpisodeEditor";
import { PublishCrumbs } from "./PublishCrumbs";
import { ThumbOption } from "./ThumbnailPicker";

/** Cover of a series as a thumbnail option for one of its episodes (path relative to the episode folder). */
export const coverOption = (sid: string, cover?: string | null): ThumbOption | undefined =>
  cover ? { path: `../../${cover}`, url: seriesFileUrl(sid, cover), label: "Cover" } : undefined;

function EpisodeCard({ ep, onEdit, onChanged }: { ep: PublishEpisode; onEdit: () => void; onChanged: () => void }) {
  const p = ep.project;
  const busy = !!activeJob(useJobs(p.id));
  const [saving, setSaving] = useState(false);
  const thumb = p.publish.thumbnail ?? ep.thumbnails[0];
  const setReady = async (ready: boolean) => {
    setSaving(true);
    try {
      await api.savePublish(p.id, { ...p.publish, ready });
      onChanged();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setSaving(false);
    }
  };
  const worst = worstStatus(ep.checks);
  return (
    <Card className={cn("gap-0 py-0", p.publish.ready && "border-success/40")}>
      <div className="flex gap-3 p-3">
        <button type="button" onClick={onEdit} className="w-16 shrink-0 overflow-hidden rounded-md bg-muted" aria-label="Edit episode">
          <AspectRatio ratio={9 / 16}>
            {thumb ? <img src={fileUrl(p.id, thumb)} alt="" loading="lazy" className="size-full object-cover" />
              : <div className="flex size-full items-center justify-center text-muted-foreground"><Clapperboard className="size-5" /></div>}
          </AspectRatio>
        </button>
        <div className="min-w-0 flex-1 space-y-2">
          <div className="flex items-start gap-2">
            <Badge variant="outline" className="shrink-0">EP {p.episode_number}</Badge>
            <div className="min-w-0 truncate font-medium leading-6">{projectTitle(p)}</div>
          </div>
          <div className="flex flex-wrap items-center gap-1">
            <CheckBadges checks={ep.checks} projectId={p.id} />
            {p.publish.final && <Badge variant="secondary" className="text-[10px]">rendered</Badge>}
            {busy && <Badge className="bg-primary/15 text-[10px] text-primary">job running</Badge>}
          </div>
        </div>
      </div>
      <div className="flex items-center gap-2 border-t px-3 py-2">
        <Switch id={`ready-${p.id}`} checked={p.publish.ready} disabled={saving || busy} onCheckedChange={setReady} />
        <Label htmlFor={`ready-${p.id}`} className="mr-auto text-sm">Ready</Label>
        {worst === "fail" && !p.publish.ready && <span className="text-xs text-destructive">not ready</span>}
        <Button size="sm" variant="outline" onClick={onEdit}><Pencil />Edit</Button>
      </div>
    </Card>
  );
}

/** Publish view of one series: summary, package export, episode list with an editor sheet, series cleanup. */
export function SeriesPublish({ seriesId }: { seriesId: string }) {
  const data = useFetch(() => api.publishSeries(seriesId), [seriesId]);
  const jobs = useJobs(seriesId);
  const pkgRunning = activeJob(jobs);
  const [editing, setEditing] = useState<string | null>(null);
  const desktop = useMinWidth(768);

  useJobEvents((j) => (j.project_id === seriesId || j.project_id.startsWith(`${seriesId}-ep`)) && j.status !== "running", (j) => {
    void data.reload();
    if (j.kind === "package" && j.project_id === seriesId) {
      if (j.status === "done") toast.success("Package ready to download");
      else if (j.status === "error") toast.error(`Package failed: ${j.error ?? "unknown error"}`);
    }
  });

  const buildPackage = async () => {
    try { await api.buildPackage(seriesId); toast("Building package…"); } catch (e) { toast.error((e as Error).message); }
  };

  if (data.error && !data.data) return (
    <div className="space-y-4"><PublishCrumbs current={seriesId} /><ApiUnavailable error={data.error} what="Publish" /></div>
  );
  if (!data.data) return (
    <div className="space-y-4"><Skeleton className="h-5 w-40" /><Skeleton className="h-36" />
      <div className="grid gap-3 md:grid-cols-2"><Skeleton className="h-32" /><Skeleton className="h-32" /></div></div>
  );

  const { series, episodes, packages } = data.data;
  const title = series.title || series.premise;
  const sorted = [...episodes].sort((a, b) => (a.project.episode_number ?? 0) - (b.project.episode_number ?? 0));
  const ready = episodes.filter((e) => e.project.publish.ready).length;
  const rendered = episodes.filter((e) => e.project.publish.final).length;
  const warned = episodes.filter((e) => worstStatus(e.checks) !== "ok").length;
  const current = episodes.find((e) => e.project.id === editing);
  const pkgs = [...packages].sort((a, b) => b.modified.localeCompare(a.modified));

  return (
    <div className="space-y-5">
      <PublishCrumbs current={title} />

      <div className="flex gap-4">
        <div className="w-20 shrink-0 overflow-hidden rounded-lg border bg-muted sm:w-28">
          <AspectRatio ratio={3 / 4}>
            {series.cover ? <img src={seriesFileUrl(series.id, series.cover)} alt="" className="size-full object-cover" />
              : <div className="flex size-full items-center justify-center text-muted-foreground"><Clapperboard className="size-6" /></div>}
          </AspectRatio>
        </div>
        <div className="min-w-0 flex-1 space-y-2">
          <h1 className="text-xl font-bold tracking-tight sm:text-2xl">{title}</h1>
          {series.logline && <p className="line-clamp-3 text-sm text-muted-foreground">{series.logline}</p>}
          <Button asChild variant="link" size="sm" className="h-auto p-0"><a href={href(`series/${series.id}`)}>Open series</a></Button>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-3">
        <Stat label="Ready" value={`${ready}/${episodes.length}`} hint={`${series.episode_count} planned`} />
        <Stat label="Rendered" value={rendered} hint="publish versions" />
        <Stat label="Warnings" value={warned} hint="with issues" className={warned ? "border-warning/40" : undefined} />
      </div>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle>Export package</CardTitle>
          <CardDescription>Zip of every episode's publish version (or latest output), cover, captions/hashtags and subtitles</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <JobBar jobs={jobs.filter((j) => j.kind === "package")} />
          <Button onClick={buildPackage} disabled={!!pkgRunning || !episodes.length}><Package />Export package</Button>
          {pkgs.length > 0 && (
            <ul className="divide-y rounded-lg border">
              {pkgs.map((f, i) => (
                <li key={f.path} className="flex items-center gap-3 px-3 py-2">
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-mono text-xs">{f.path.split("/").pop()}</div>
                    <div className="text-xs text-muted-foreground">{fmtDate(f.modified)} · {fmtBytes(f.size)}{i === 0 ? " · latest" : ""}</div>
                  </div>
                  <Button asChild size="sm" variant={i === 0 ? "default" : "outline"}>
                    <a href={seriesFileUrl(series.id, f.path)} download><Download />Download</a>
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-muted-foreground">Episodes</h2>
        {!sorted.length ? <EmptyState>No episodes yet. Create them on the Series page.</EmptyState> : (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {sorted.map((ep) => (
              <EpisodeCard key={ep.project.id} ep={ep} onEdit={() => setEditing(ep.project.id)} onChanged={() => void data.reload()} />
            ))}
          </div>
        )}
      </section>

      <Card className="gap-3">
        <Collapsible>
          <CardHeader>
            <CollapsibleTrigger asChild>
              <button type="button" className="group flex w-full items-center justify-between gap-2 text-left">
                <div>
                  <CardTitle>Series cleanup</CardTitle>
                  <CardDescription>Unused covers, portraits and old packages (episodes have their own cleanup)</CardDescription>
                </div>
                <ChevronDown className="size-4 shrink-0 transition-transform group-data-[state=open]:rotate-180" />
              </button>
            </CollapsibleTrigger>
          </CardHeader>
          <CollapsibleContent><CardContent className="pt-3"><CleanupPanel kind="series" id={series.id} /></CardContent></CollapsibleContent>
        </Collapsible>
      </Card>

      <Sheet open={!!editing} onOpenChange={(o) => !o && setEditing(null)}>
        <SheetContent side={desktop ? "right" : "bottom"}
          className={cn("gap-0 p-0", desktop ? "w-full sm:max-w-2xl" : "h-[94svh] rounded-t-2xl")}>
          <SheetHeader className="border-b pr-12">
            <SheetTitle className="truncate">{current ? `EP ${current.project.episode_number} · ${projectTitle(current.project)}` : "Episode"}</SheetTitle>
            <SheetDescription>Publish settings, render and cleanup</SheetDescription>
          </SheetHeader>
          <div className="min-h-0 flex-1 overflow-y-auto p-4 pb-8">
            {current ? <EpisodeEditor data={current} cover={coverOption(series.id, series.cover)} onChanged={() => void data.reload()} />
              : <Skeleton className="h-96" />}
          </div>
        </SheetContent>
      </Sheet>
    </div>
  );
}
