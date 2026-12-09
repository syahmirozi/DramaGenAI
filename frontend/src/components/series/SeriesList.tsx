import { useCallback, useEffect, useState } from "react";
import { CircleCheck, Clapperboard, Film, FileUp, LoaderCircle, Plus } from "lucide-react";
import { toast } from "sonner";
import { api, fileUrl, Job, Project, seriesFileUrl, SeriesDetail } from "@/api";
import { PageHeader } from "@/components/PageHeader";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { AspectRatio } from "@/components/ui/aspect-ratio";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { activeJob, useJobEvents, useJobs } from "@/lib/jobs";
import { href, navigate } from "@/lib/router";
import { CoverImage } from "./CoverImage";
import { NewDramaDialog } from "./NewDramaDialog";
import { NewSeriesDialog } from "./NewSeriesDialog";
import { errText, FilePickButton, modeLabel, timeAgo, toastError } from "./shared";

const ownedBy = (sid: string) => (id: string) => id === sid || id.startsWith(sid + "-ep");

/** #/series: all series + standalone dramas. */
export function SeriesList() {
  const [series, setSeries] = useState<SeriesDetail[] | null>(null);
  const [seriesErr, setSeriesErr] = useState<string | null>(null);
  const [projects, setProjects] = useState<Project[] | null>(null);
  const jobs = useJobs();

  const load = useCallback(() => {
    api.seriesList().then((s) => { setSeries(s); setSeriesErr(null); })
      .catch((e) => { setSeries((p) => p ?? []); setSeriesErr(errText(e)); });
    api.projects().then(setProjects).catch((e) => { setProjects((p) => p ?? []); toastError(e); });
  }, []);
  useEffect(() => { load(); }, [load]);
  useJobEvents((j) => j.status !== "running", load);

  const newSeries = <Button><Plus /> New series</Button>;
  const [importing, setImporting] = useState(false);
  const importZip = async (f: File) => {  // a series or drama exported on another PC
    setImporting(true);
    try {
      const r = await api.importItem(f);
      toast.success(`Imported ${r.title}${r.renamed_from ? " (as a copy: it already exists here)" : ""}`);
      navigate(r.kind === "series" ? `series/${r.id}` : `episode/${r.id}`);
    } catch (e) { toastError(e); } finally { setImporting(false); }
  };
  return (
    <div className="space-y-8">
      <section>
        <PageHeader title="Series" description="Multi-episode vertical dramas" actions={<>
          <FilePickButton accept=".zip" variant="outline" disabled={importing} onFile={importZip}>
            {importing ? <LoaderCircle className="animate-spin" /> : <FileUp />} Import
          </FilePickButton>
          <NewSeriesDialog trigger={newSeries} />
        </>} />
        {seriesErr && (
          <Alert variant="destructive" className="mb-4">
            <AlertTitle>Couldn't load series</AlertTitle>
            <AlertDescription>{seriesErr}. If the API was just updated, restart the DramaGen-API service.</AlertDescription>
          </Alert>
        )}
        {series == null ? (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
            {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="aspect-[3/4] rounded-xl" />)}
          </div>
        ) : series.length === 0 ? (
          !seriesErr && (
            <Card className="items-center gap-3 px-6 py-10 text-center">
              <Clapperboard className="size-10 text-muted-foreground" />
              <div>
                <p className="font-medium">No series yet</p>
                <p className="text-sm text-muted-foreground">Type a premise and the AI plans the whole season for you.</p>
              </div>
              <NewSeriesDialog trigger={newSeries} />
            </Card>
          )
        ) : (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
            {series.map((s) => <SeriesCard key={s.id} s={s} job={activeJob(jobs.filter((j) => ownedBy(s.id)(j.project_id)))} />)}
          </div>
        )}
      </section>

      <Separator />

      <section className="space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h2 className="text-lg font-semibold">Standalone dramas</h2>
            <p className="text-sm text-muted-foreground">Single-episode projects · open one to turn it into a series</p>
          </div>
          <NewDramaDialog trigger={<Button variant="outline"><Plus /> New single drama</Button>} />
        </div>
        {projects == null ? (
          <div className="grid gap-2 sm:grid-cols-2">{[0, 1].map((i) => <Skeleton key={i} className="h-20 rounded-xl" />)}</div>
        ) : projects.length === 0 ? (
          <p className="text-sm text-muted-foreground">None yet.</p>
        ) : (
          <div className="grid gap-2 sm:grid-cols-2">
            {[...projects].sort((a, b) => b.updated_at.localeCompare(a.updated_at)).map((p) => (
              <DramaRow key={p.id} p={p} job={activeJob(jobs.filter((j) => j.project_id === p.id))} />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

function JobBadge({ job }: { job: Job }) {
  return (
    <Badge className="max-w-full bg-black/70 text-white backdrop-blur">
      <LoaderCircle className="animate-spin" /><span className="truncate">{job.kind} {Math.round(job.progress * 100)}%</span>
    </Badge>
  );
}

function SeriesCard({ s, job }: { s: SeriesDetail; job?: Job }) {
  const planned = s.storyline.length || s.episode_count;
  const done = s.episodes.filter((e) => e.output).length;
  return (
    <a href={href(`series/${s.id}`)} className="group block rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-ring">
      <Card className="h-full gap-0 overflow-hidden py-0 transition-colors group-hover:border-primary/50">
        <CoverImage src={seriesFileUrl(s.id, s.cover)} title={s.title ?? "Writing bible…"} kicker={s.genre}>
          {job && <div className="absolute top-2 left-2 right-2"><JobBadge job={job} /></div>}
        </CoverImage>
        <div className="flex flex-1 flex-col gap-2 p-3">
          <p className="line-clamp-2 text-xs text-muted-foreground">{s.logline || s.premise}</p>
          <div className="flex flex-wrap gap-1">
            <Badge variant="outline" className="capitalize">{s.style}</Badge>
            <Badge variant="outline">{modeLabel(s.video_mode)}</Badge>
          </div>
          <div className="mt-auto flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5 text-xs text-muted-foreground">
            <span><span className="font-medium text-foreground">EP {s.episodes.length}/{planned}</span>{done > 0 && ` · ${done} done`}</span>
            <span>{timeAgo(s.updated_at)}</span>
          </div>
        </div>
      </Card>
    </a>
  );
}

function DramaRow({ p, job }: { p: Project; job?: Job }) {
  const shots = p.story?.scenes.flatMap((s) => s.shots) ?? [];
  const thumb = shots.find((s) => s.keyframe)?.keyframe ?? p.story?.characters.find((c) => c.portrait)?.portrait;
  return (
    <a href={href(`episode/${p.id}`)} className="group block rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-ring">
      <Card className="flex-row items-center gap-3 p-3 transition-colors group-hover:border-primary/50">
        <div className="w-12 shrink-0 overflow-hidden rounded-md bg-muted">
          <AspectRatio ratio={9 / 16}>
            {thumb ? <img src={fileUrl(p.id, thumb)} alt="" loading="lazy" className="size-full object-cover" />
              : <div className="flex size-full items-center justify-center"><Film className="size-4 text-muted-foreground" /></div>}
          </AspectRatio>
        </div>
        <div className="min-w-0 flex-1 space-y-1">
          <div className="truncate font-medium">{p.story?.title ?? "Writing script…"}</div>
          <p className="line-clamp-1 text-xs text-muted-foreground">{p.story?.logline ?? p.premise}</p>
          <div className="flex flex-wrap items-center gap-1">
            {job ? (
              <Badge variant="secondary" className="text-primary"><LoaderCircle className="animate-spin" />{job.kind}</Badge>
            ) : p.output ? (
              <Badge variant="secondary" className="text-success"><CircleCheck />Done</Badge>
            ) : null}
            <Badge variant="outline">{modeLabel(p.video_mode)}</Badge>
            <span className="text-xs text-muted-foreground">{timeAgo(p.updated_at)}</span>
          </div>
        </div>
      </Card>
    </a>
  );
}
