import { useCallback, useEffect, useState } from "react";
import { BookOpen, Clapperboard, Download, ImageIcon, LoaderCircle, MapPin, Package, Rocket, Sparkles, Users } from "lucide-react";
import { api, formatLabel, seriesFileUrl, SeriesDetail } from "@/api";
import { JobBar } from "@/components/JobBar";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import {
  Breadcrumb, BreadcrumbItem, BreadcrumbLink, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator,
} from "@/components/ui/breadcrumb";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { activeJob, useJobEvents, useJobs } from "@/lib/jobs";
import { href } from "@/lib/router";
import { CoverImage } from "./CoverImage";
import { CoverTab } from "./CoverTab";
import { EpisodesTab } from "./EpisodesTab";
import { LocationsTab } from "./LocationsTab";
import { ProductCard } from "./ProductCard";
import { SeriesCharactersTab } from "./SeriesCharactersTab";
import { modeLabel, toastError, errText } from "./shared";
import { StoryTab } from "./StoryTab";

/** #/series/<sid>: bible state, episodes, story, characters, cover. */
export function SeriesDetailView({ sid }: { sid: string }) {
  const [series, setSeries] = useState<SeriesDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState("episodes");
  const jobs = useJobs(sid);
  const epJobs = useJobs((id) => id.startsWith(sid + "-ep"));
  const active = activeJob(jobs);
  const busy = !!active;

  const load = useCallback(
    () => api.series(sid).then((s) => { setSeries(s); setError(null); }).catch((e) => setError(errText(e))), [sid]);
  useEffect(() => { load(); }, [load]);
  useJobEvents((j) => j.project_id === sid || j.project_id.startsWith(sid + "-ep"), () => { load(); });

  const crumbs = (
    <Breadcrumb>
      <BreadcrumbList>
        <BreadcrumbItem><BreadcrumbLink href={href("series")}>Series</BreadcrumbLink></BreadcrumbItem>
        <BreadcrumbSeparator />
        <BreadcrumbItem><BreadcrumbPage className="max-w-[60vw] truncate">{series?.title ?? (series ? "New series" : "…")}</BreadcrumbPage></BreadcrumbItem>
      </BreadcrumbList>
    </Breadcrumb>
  );

  if (!series) {
    return (
      <div className="space-y-4">
        {crumbs}
        {error ? (
          <Alert variant="destructive">
            <AlertTitle>Couldn't load this series</AlertTitle>
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        ) : (
          <div className="flex gap-4">
            <Skeleton className="h-28 w-20 rounded-lg" />
            <div className="flex-1 space-y-2"><Skeleton className="h-7 w-2/3" /><Skeleton className="h-4 w-full" /><Skeleton className="h-4 w-1/2" /></div>
          </div>
        )}
      </div>
    );
  }

  const hasBible = !!series.title || series.storyline.length > 0;
  return (
    <div className="space-y-4">
      {crumbs}
      <header className="flex gap-4">
        <div className="w-20 shrink-0 overflow-hidden rounded-lg border sm:w-28">
          <CoverImage src={seriesFileUrl(series.id, series.cover)} />
        </div>
        <div className="min-w-0 flex-1 space-y-2">
          <h1 className="text-2xl leading-tight font-bold tracking-tight">{series.title ?? "Writing bible…"}</h1>
          <p className="line-clamp-3 text-sm text-muted-foreground">{series.logline || series.premise}</p>
          <div className="flex flex-wrap items-center gap-1">
            {series.format && series.format !== "drama" && <Badge>{formatLabel(series.format)}</Badge>}
            <Badge variant="secondary" className="capitalize">{series.genre}</Badge>
            <Badge variant="outline" className="capitalize">{series.style}</Badge>
            <Badge variant="outline">{modeLabel(series.video_mode)}</Badge>
            <Badge variant="outline">{series.storyline.length || series.episode_count} × {series.episode_seconds}s</Badge>
            <Button asChild size="xs" variant="ghost"><a href={href(`publish/${series.id}`)}><Rocket /> Publish…</a></Button>
            <Button asChild size="xs" variant="ghost" title="Download the series with every episode as a .zip (Import it on another PC)">
              <a href={api.exportUrl("series", series.id)} download><Download /> Export</a>
            </Button>
          </div>
        </div>
      </header>

      <JobBar jobs={jobs} />

      {!hasBible ? (
        <Card className="items-center gap-3 px-6 py-10 text-center">
          {active ? (
            <>
              <LoaderCircle className="size-8 animate-spin text-primary" />
              <p className="font-medium">Writing the series bible…</p>
              <p className="text-sm text-muted-foreground">{active.message || active.status}</p>
              <Progress value={Math.round(active.progress * 100)} className="h-1.5 max-w-xs" />
            </>
          ) : (
            <>
              <BookOpen className="size-8 text-muted-foreground" />
              <p className="font-medium">No series bible yet</p>
              <p className="max-w-md text-sm text-muted-foreground">"{series.premise}"</p>
              <Button onClick={() => api.runSeries(series.id, "outline").catch(toastError)}><Sparkles /> Write bible</Button>
            </>
          )}
        </Card>
      ) : (
        <Tabs value={tab} onValueChange={setTab}>
          <TabsList className="w-full sm:w-auto">
            <TabsTrigger value="episodes"><Clapperboard className="hidden sm:block" />Episodes</TabsTrigger>
            <TabsTrigger value="story"><BookOpen className="hidden sm:block" />Story</TabsTrigger>
            <TabsTrigger value="characters"><Users className="hidden sm:block" />Characters</TabsTrigger>
            <TabsTrigger value="locations"><MapPin className="hidden sm:block" />Places</TabsTrigger>
            <TabsTrigger value="cover"><ImageIcon className="hidden sm:block" />Cover</TabsTrigger>
            {series.format === "ad" && <TabsTrigger value="product"><Package className="hidden sm:block" />Product</TabsTrigger>}
          </TabsList>
          <TabsContent value="episodes" className="pt-2"><EpisodesTab series={series} epJobs={epJobs} /></TabsContent>
          {/* forceMount keeps unsaved drafts when switching tabs */}
          <TabsContent value="story" forceMount className="pt-2 data-[state=inactive]:hidden">
            <StoryTab series={series} busy={busy} onSaved={setSeries} />
          </TabsContent>
          <TabsContent value="characters" forceMount className="pt-2 data-[state=inactive]:hidden">
            <SeriesCharactersTab series={series} busy={busy} onSaved={setSeries} />
          </TabsContent>
          <TabsContent value="locations" forceMount className="pt-2 data-[state=inactive]:hidden">
            <LocationsTab series={series} busy={busy} onSaved={setSeries} />
          </TabsContent>
          <TabsContent value="cover" className="pt-2"><CoverTab series={series} busy={busy} onSaved={setSeries} /></TabsContent>
          {series.format === "ad" && (
            <TabsContent value="product" className="pt-2">
              <ProductCard brief={series.brief} busy={busy} url={(rel) => seriesFileUrl(series.id, rel) ?? ""}
                saveBrief={async (b) => setSeries(await api.updateSeries(series.id, { brief: b }))}
                upload={async (what, file) => setSeries(await api.uploadBriefFile("series", series.id, what, file) as SeriesDetail)}
                remove={async (rel) => setSeries(await api.removeBriefFile("series", series.id, rel) as SeriesDetail)} />
            </TabsContent>
          )}
        </Tabs>
      )}
    </div>
  );
}
