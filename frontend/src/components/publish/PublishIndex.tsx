import { CheckCircle2, ChevronRight, Clapperboard, Film } from "lucide-react";
import { api, Project, seriesFileUrl, SeriesDetail } from "@/api";
import { ApiUnavailable, EmptyState } from "@/components/analytics/common";
import { useFetch } from "@/components/analytics/useFetch";
import { PageHeader } from "@/components/PageHeader";
import { AspectRatio } from "@/components/ui/aspect-ratio";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { href } from "@/lib/router";

function SeriesTile({ s }: { s: SeriesDetail }) {
  const ready = s.episodes.filter((e) => e.ready).length;
  const rendered = s.episodes.filter((e) => e.publish_final).length;
  return (
    <a href={href(`publish/${s.id}`)} className="group block rounded-xl focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
      <Card className="gap-0 overflow-hidden py-0 transition-colors group-hover:border-primary/50">
        <AspectRatio ratio={3 / 4} className="bg-muted">
          {s.cover ? <img src={seriesFileUrl(s.id, s.cover)} alt="" loading="lazy" className="size-full object-cover" />
            : <div className="flex size-full items-center justify-center text-muted-foreground"><Clapperboard className="size-8" /></div>}
          {ready > 0 && ready === s.episodes.length && (
            <Badge className="absolute top-2 left-2 bg-success text-black"><CheckCircle2 />All ready</Badge>
          )}
        </AspectRatio>
        <div className="space-y-1.5 p-3">
          <div className="line-clamp-2 text-sm leading-snug font-medium">{s.title || s.premise}</div>
          <div className="flex flex-wrap gap-1">
            <Badge variant="secondary" className="text-[10px]">{ready}/{s.episodes.length} ready</Badge>
            <Badge variant="outline" className="text-[10px]">{s.episodes.length}/{s.episode_count} created</Badge>
            {rendered > 0 && <Badge variant="outline" className="text-[10px]">{rendered} rendered</Badge>}
          </div>
        </div>
      </Card>
    </a>
  );
}

function DramaRow({ p }: { p: Project }) {
  return (
    <a href={href(`publish/p/${p.id}`)}
      className="flex items-center gap-3 rounded-xl border bg-card p-3 transition-colors hover:border-primary/50">
      <div className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground"><Film className="size-5" /></div>
      <div className="min-w-0 flex-1">
        <div className="truncate font-medium">{p.publish?.title || p.story?.title || p.premise}</div>
        <div className="flex flex-wrap items-center gap-1.5 pt-1">
          <Badge variant="outline" className="text-[10px] capitalize">{p.genre}</Badge>
          {p.output ? <Badge variant="secondary" className="text-[10px]">rendered</Badge>
            : <Badge variant="outline" className="text-[10px] text-muted-foreground">no output</Badge>}
          {p.publish?.ready && <Badge className="bg-success/15 text-[10px] text-success">ready</Badge>}
        </div>
      </div>
      <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
    </a>
  );
}

/** Pick a series or a standalone drama to prepare for posting. */
export function PublishIndex() {
  const series = useFetch(() => api.seriesList(), []);
  const projects = useFetch(() => api.projects(), []);
  const standalone = (projects.data ?? []).filter((p) => !p.series_id);
  return (
    <div className="space-y-6">
      <PageHeader title="Publish" description="Final checks, captions, trims and cleanup before you post" />

      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-muted-foreground">Series</h2>
        {series.error && !series.data ? <ApiUnavailable error={series.error} what="Series" />
          : !series.data ? (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
              {Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="aspect-[3/5]" />)}
            </div>
          ) : !series.data.length ? <EmptyState>No series yet. Create one on the Series page.</EmptyState> : (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
              {series.data.map((s) => <SeriesTile key={s.id} s={s} />)}
            </div>
          )}
      </section>

      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-muted-foreground">Standalone dramas</h2>
        {projects.error && !projects.data ? <ApiUnavailable error={projects.error} what="Projects" />
          : !projects.data ? <div className="space-y-2"><Skeleton className="h-16" /><Skeleton className="h-16" /></div>
          : !standalone.length ? <EmptyState>No standalone dramas.</EmptyState> : (
            <div className="grid gap-2 md:grid-cols-2">{standalone.map((p) => <DramaRow key={p.id} p={p} />)}</div>
          )}
      </section>
    </div>
  );
}
