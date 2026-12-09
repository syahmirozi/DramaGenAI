import { useCallback, useEffect, useMemo, useState } from "react";
import { Clapperboard, Download, LoaderCircle, Rocket, Save, ScrollText } from "lucide-react";
import { toast } from "sonner";
import { api, fileUrl, formatLabel, Project, SeriesDetail, Stage, Story } from "@/api";
import { modeHint, useVideoModes } from "@/lib/videoModes";
import { JobBar } from "@/components/JobBar";
import { PageHeader } from "@/components/PageHeader";
import { EpisodeCharacters } from "@/components/episode/EpisodeCharacters";
import { EpisodeCrumbs } from "@/components/episode/EpisodeCrumbs";
import { OutputPanel } from "@/components/episode/OutputPanel";
import { ScriptEditor } from "@/components/episode/ScriptEditor";
import { StageBar } from "@/components/episode/StageBar";
import { Storyboard } from "@/components/episode/Storyboard";
import { allShots, EditFn, mergeMedia, RunOpts } from "@/components/episode/story";
import { ConvertToSeriesDialog } from "@/components/series/ConvertToSeriesDialog";
import { ProductCard } from "@/components/series/ProductCard";
import { errText, modeLabel, toastError } from "@/components/series/shared";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { activeJob, useJobEvents, useJobs } from "@/lib/jobs";
import { href } from "@/lib/router";

/** #/episode/<pid>: editor for a standalone drama or a series episode. */
export default function EpisodePage({ projectId }: { projectId: string }) {
  return <EpisodeEditor key={projectId} pid={projectId} />;
}

function EpisodeEditor({ pid }: { pid: string }) {
  const videoModes = useVideoModes();
  const [project, setProject] = useState<Project | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [series, setSeries] = useState<SeriesDetail | null>(null);
  const [tab, setTab] = useState("storyboard");
  const [draft, setDraft] = useState<Story | null>(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const jobs = useJobs(pid);
  const active = activeJob(jobs);
  const busy = !!active;

  const load = useCallback(
    () => api.project(pid).then((p) => { setProject(p); setError(null); }).catch((e) => setError(errText(e))), [pid]);
  useEffect(() => { load(); }, [load]);
  useJobEvents((j) => j.project_id === pid, () => { load(); });

  // take server state unless the user has unsaved edits
  useEffect(() => { if (project && !dirty) setDraft(project.story ?? null); }, [project, dirty]);

  const sid = project?.series_id;
  useEffect(() => { if (sid) api.series(sid).then(setSeries).catch(() => setSeries(null)); }, [sid]);

  const edit: EditFn = (fn) => {
    if (!draft) return;
    const copy: Story = structuredClone(draft);
    fn(copy);
    setDraft(copy);
    setDirty(true);
  };

  const save = async () => {
    if (!draft || !project) return false;
    setSaving(true);
    try {
      setProject(await api.saveStory(pid, mergeMedia(draft, project.story)));
      setDirty(false);
      return true;
    } catch (e) { toastError(e); return false; } finally { setSaving(false); }
  };

  const run = async (stage: Stage, opts: RunOpts = {}) => {
    if (dirty && !(await save())) return;
    try { await api.run(pid, stage, opts); } catch (e) { toastError(e); }
  };

  const sync = async () => {
    if (dirty && !(await save())) return;
    try {
      setProject(await api.syncCharacters(pid));
      setDirty(false);
      toast.success("Characters synced from the series");
    } catch (e) { toastError(e); }
  };

  const patch = (data: Partial<Pick<Project, "style" | "video_mode">>) =>
    api.settings(pid, data).then(setProject).catch(toastError);

  const shots = useMemo(() => (draft ? allShots(draft) : []), [draft]);
  const total = shots.reduce((a, s) => a + s.duration_s, 0);

  if (!project) {
    return error ? (
      <Alert variant="destructive">
        <AlertTitle>Couldn't load this drama</AlertTitle>
        <AlertDescription>{error}</AlertDescription>
      </Alert>
    ) : (
      <div className="space-y-4">
        <Skeleton className="h-4 w-40" /><Skeleton className="h-8 w-2/3" /><Skeleton className="h-4 w-full" />
        <Skeleton className="h-32 w-full rounded-xl" />
      </div>
    );
  }

  const counts = {
    shots: shots.length,
    keyframes: shots.filter((s) => s.keyframe).length,
    clips: shots.filter((s) => s.clip && (s.clip_model ?? "wan5b") === project.video_mode).length,
    voices: shots.filter((s) => s.dialogue.every((l) => l.audio)).length,
    sfx: shots.filter((s) => s.sfx).length,
  };
  const publishHref = project.series_id ? href(`publish/${project.series_id}`) : href(`publish/p/${project.id}`);

  return (
    <div className="space-y-4">
      <PageHeader title={draft?.title ?? "Writing script…"} description={draft?.logline ?? project.premise}
        actions={<>
          {!project.series_id && project.story && (
            <ConvertToSeriesDialog project={project}
              trigger={<Button size="sm" variant="outline" disabled={busy}><Clapperboard /> Turn into series</Button>} />
          )}
          <Button asChild size="sm" variant="outline"><a href={publishHref}><Rocket /> Publish…</a></Button>
          {!project.series_id && (
            <Button asChild size="sm" variant="outline" title="Download this drama as a .zip (Import it on another PC)">
              <a href={api.exportUrl("project", project.id)} download><Download /> Export</a>
            </Button>
          )}
        </>}>
        <EpisodeCrumbs project={project} series={series} />
      </PageHeader>

      <div className="flex flex-wrap items-center gap-2">
        <Select value={project.style} disabled={busy} onValueChange={(v) => patch({ style: v as Project["style"] })}>
          <SelectTrigger size="sm" aria-label="Image style"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="realistic">Realistic</SelectItem>
            <SelectItem value="anime">Anime</SelectItem>
          </SelectContent>
        </Select>
        <Select value={project.video_mode} disabled={busy} onValueChange={(v) => patch({ video_mode: v as Project["video_mode"] })}>
          <SelectTrigger size="sm" aria-label="Video mode"><SelectValue>{modeLabel(project.video_mode)}</SelectValue></SelectTrigger>
          <SelectContent>
            {videoModes.map((m) => (
              <SelectItem key={m.key} value={m.key} disabled={!m.available && m.key !== project.video_mode}>
                {m.label} <span className="text-xs text-muted-foreground">· {modeHint(m)}</span>
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {project.format && project.format !== "drama" && <Badge variant="secondary">{formatLabel(project.format)}</Badge>}
        <Badge variant="outline" className="capitalize">{project.genre}</Badge>
        <Badge variant="outline">target {project.target_seconds}s</Badge>
      </div>

      {project.format === "ad" && !project.series_id && (  // episodes use the series' Product tab
        <ProductCard brief={project.brief} busy={busy} url={(rel) => fileUrl(project.id, rel) ?? ""}
          saveBrief={async (b) => setProject(await api.settings(pid, { brief: b }))}
          upload={async (what, file) => setProject(await api.uploadBriefFile("project", pid, what, file) as Project)}
          remove={async (rel) => setProject(await api.removeBriefFile("project", pid, rel) as Project)} />
      )}

      <StageBar project={project} story={draft} counts={counts} busy={busy} run={run} />
      <JobBar jobs={jobs} />

      <Tabs value={tab} onValueChange={setTab}>
        <div className="flex flex-wrap items-center gap-2">
          <TabsList className="w-full sm:w-auto">
            <TabsTrigger value="storyboard">Storyboard</TabsTrigger>
            <TabsTrigger value="script">Script</TabsTrigger>
            <TabsTrigger value="characters">Characters</TabsTrigger>
            <TabsTrigger value="output">Output</TabsTrigger>
          </TabsList>
          <div className="ml-auto flex items-center gap-2">
            {draft && <span className="text-sm text-muted-foreground">{shots.length} shots · {total.toFixed(1)}s</span>}
            {dirty && (
              <Button size="sm" onClick={save} disabled={busy || saving}>
                {saving ? <LoaderCircle className="animate-spin" /> : <Save />} Save edits
              </Button>
            )}
          </div>
        </div>

        {!draft ? (
          <Card className="items-center gap-3 px-6 py-10 text-center">
            {active ? (
              <><LoaderCircle className="size-8 animate-spin text-primary" /><p className="text-sm text-muted-foreground">Writing the script…</p></>
            ) : (
              <>
                <ScrollText className="size-8 text-muted-foreground" />
                <p className="text-sm text-muted-foreground">No script yet.</p>
                <Button onClick={() => run("script")}><ScrollText /> Write script</Button>
              </>
            )}
          </Card>
        ) : (
          <>
            <TabsContent value="storyboard" className="pt-2">
              <Storyboard project={project} story={draft} busy={busy} dirty={dirty} saving={saving} run={run} edit={edit} save={save} />
            </TabsContent>
            <TabsContent value="script" className="pt-2"><ScriptEditor story={draft} edit={edit} /></TabsContent>
            <TabsContent value="characters" className="pt-2">
              <EpisodeCharacters project={project} story={draft} busy={busy} run={run} edit={edit} onSync={sync} />
            </TabsContent>
            <TabsContent value="output" className="pt-2">
              <OutputPanel project={project} setProject={setProject} busy={busy} publishHref={publishHref} />
            </TabsContent>
          </>
        )}
      </Tabs>
    </div>
  );
}
