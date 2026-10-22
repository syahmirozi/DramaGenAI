import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown, Download, Film, Save, Sparkles, Subtitles } from "lucide-react";
import { toast } from "sonner";
import { api, fileUrl, fmtBytes, fmtSeconds, MediaFile, PublishEpisode, PublishMeta } from "@/api";
import { EmptyState } from "@/components/analytics/common";
import { fmtDate } from "@/components/analytics/useFetch";
import { JobBar } from "@/components/JobBar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Slider } from "@/components/ui/slider";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { activeJob, useJobEvents, useJobs } from "@/lib/jobs";
import { cn } from "@/lib/utils";
import { ChecksList } from "./Checks";
import { CleanupPanel } from "./CleanupPanel";
import { HashtagInput } from "./HashtagInput";
import { ThumbOption, ThumbnailPicker } from "./ThumbnailPicker";
import { VideoEditor } from "./VideoEditor";

const CAPTION_MAX = 2200;   // TikTok caption limit
const TITLE_MAX = 100;
const r1 = (n: number) => Math.round(n * 10) / 10;
// `final` is written by the render job, never by the form
const key = (m: PublishMeta) => JSON.stringify({ ...m, final: null });

const mediaLabel = (f: MediaFile) =>
  [fmtDate(f.modified), fmtBytes(f.size), f.duration_s ? fmtSeconds(f.duration_s) : null].filter(Boolean).join(" · ");

export const projectTitle = (p: PublishEpisode["project"]) =>
  p.publish?.title || p.story?.title || p.premise.slice(0, 60);

/** Publish metadata + light edits for one episode/drama: preview, trim, cards, thumbnail, render, downloads, checks, cleanup. */
export function EpisodeEditor({ data, cover, onChanged }:
  { data: PublishEpisode; cover?: ThumbOption; onChanged: () => void }) {
  const p = data.project;
  const pid = p.id;
  const base = p.publish;
  const jobs = useJobs(pid);
  const running = activeJob(jobs);
  const [form, setForm] = useState<PublishMeta>(base);
  const [saving, setSaving] = useState(false);
  const prevBase = useRef(key(base));

  // adopt server changes (e.g. after a render) unless the user has unsaved edits
  useEffect(() => {
    const k = key(base);
    setForm((f) => (key(f) === prevBase.current ? base : f));
    prevBase.current = k;
  }, [base]);

  useJobEvents((j) => j.project_id === pid && j.status !== "running", (j) => {
    onChanged();
    if (j.kind === "publish") {
      if (j.status === "done") toast.success("Publish version rendered");
      else if (j.status === "error") toast.error(`Render failed: ${j.error ?? "unknown error"}`);
    }
    if (j.kind === "edit") {
      if (j.status === "done") toast.success("Edit rendered: it is now the publish source");
      else if (j.status === "error") toast.error(`Edit render failed: ${j.error ?? "unknown error"}`);
    }
  });

  const dirty = key(form) !== key(base);
  const locked = !!running || saving;
  const set = <K extends keyof PublishMeta>(k: K, v: PublishMeta[K]) => setForm((f) => ({ ...f, [k]: v }));

  const outputs = useMemo(() => [...data.outputs].sort((a, b) => b.modified.localeCompare(a.modified)), [data.outputs]);
  const sourcePath = form.source ?? p.output ?? outputs[0]?.path ?? null;
  const source = outputs.find((o) => o.path === sourcePath);
  const duration = source?.duration_s ?? 0;
  const keep = Math.max(0, duration - form.trim_start - form.trim_end);

  // preview: rendered publish version if present, else the source
  const [view, setView] = useState<"final" | "source">(base.final ? "final" : "source");
  useEffect(() => { if (!base.final) setView("source"); }, [base.final]);
  const videoPath = view === "final" && base.final ? base.final : sourcePath;
  const video = useRef<HTMLVideoElement>(null);
  const seek = (t: number) => { if (video.current && view === "source") video.current.currentTime = Math.max(0, t); };

  const thumbs = useMemo<ThumbOption[]>(() => {
    const list: ThumbOption[] = data.thumbnails.map((t) => ({ path: t }));
    if (cover && !data.thumbnails.some((t) => cover.path.endsWith(t) || t.endsWith(cover.path.replace(/^(\.\.\/)+/, ""))))
      list.unshift({ ...cover, label: cover.label ?? "Cover" });
    return list;
  }, [data.thumbnails, cover]);
  const thumbUrl = form.thumbnail ? thumbs.find((t) => t.path === form.thumbnail)?.url ?? fileUrl(pid, form.thumbnail)
    : thumbs[0] ? thumbs[0].url ?? fileUrl(pid, thumbs[0].path) : undefined;

  const save = async (quiet = false) => {
    setSaving(true);
    try {
      await api.savePublish(pid, { ...form, final: base.final ?? null });
      prevBase.current = key(form);
      if (!quiet) toast.success("Publish settings saved");
      onChanged();
      return true;
    } catch (e) {
      toast.error((e as Error).message);
      return false;
    } finally {
      setSaving(false);
    }
  };
  const render = async () => {
    if (dirty && !(await save(true))) return;
    try {
      await api.renderPublish(pid);
      toast("Rendering publish version…");
    } catch (e) {
      toast.error((e as Error).message);
    }
  };

  return (
    <div className="@container space-y-4">
      <JobBar jobs={jobs} />
      {p.output && <VideoEditor key={`${pid}-${p.output}`} pid={pid} busy={locked} onRendered={onChanged} />}
      <div className="grid gap-4 @3xl:grid-cols-[minmax(0,300px)_minmax(0,1fr)]">
        {/* preview + actions */}
        <div className="space-y-3 self-start @3xl:sticky @3xl:top-4">
          {base.final && (
            <ToggleGroup type="single" variant="outline" size="sm" value={view} className="w-full"
              onValueChange={(v) => v && setView(v as "final" | "source")}>
              <ToggleGroupItem value="final" className="flex-1">Publish version</ToggleGroupItem>
              <ToggleGroupItem value="source" className="flex-1">Source</ToggleGroupItem>
            </ToggleGroup>
          )}
          <div className="mx-auto w-full max-w-[260px] overflow-hidden rounded-xl border bg-black">
            {videoPath ? (
              <video ref={video} key={videoPath} src={fileUrl(pid, videoPath)} poster={thumbUrl} controls playsInline preload="metadata"
                className="aspect-[9/16] w-full bg-black object-contain"
                onLoadedMetadata={() => { if (view === "source" && form.trim_start) seek(form.trim_start); }} />
            ) : (
              <div className="flex aspect-[9/16] flex-col items-center justify-center gap-2 p-4 text-center text-sm text-muted-foreground">
                <Film className="size-6" />No video yet. Assemble the episode first.
              </div>
            )}
          </div>
          <div className="grid grid-cols-2 gap-2">
            <Button variant="outline" onClick={() => save()} disabled={!dirty || locked}><Save />Save</Button>
            <Button onClick={render} disabled={locked || !sourcePath}><Sparkles />{base.final ? "Re-render" : "Render"}</Button>
            {base.final ? (
              <Button asChild variant="secondary"><a href={fileUrl(pid, base.final)} download><Download />Final</a></Button>
            ) : <Button variant="secondary" disabled><Download />Final</Button>}
            <Button asChild variant="secondary"><a href={api.srtUrl(pid)} download><Subtitles />Subtitles</a></Button>
          </div>
          {dirty && <div className="text-center text-xs text-warning">Unsaved changes{running ? "" : " · Render saves them first"}</div>}
          {data.finals.length > 1 && (
            <div className="text-xs text-muted-foreground">{data.finals.length} publish renders on disk; older ones can go in Cleanup.</div>
          )}
        </div>

        {/* form */}
        <fieldset disabled={locked} className="min-w-0 space-y-5 disabled:opacity-80">
          <div className="space-y-2">
            <Label>Source video</Label>
            {outputs.length ? (
              <Select value={sourcePath ?? undefined} onValueChange={(v) => setForm((f) => ({ ...f, source: v === p.output ? null : v, trim_start: 0, trim_end: 0 }))}>
                <SelectTrigger className="w-full"><SelectValue placeholder="Choose an output" /></SelectTrigger>
                <SelectContent>
                  {outputs.map((o, i) => (
                    <SelectItem key={o.path} value={o.path}>
                      <span className="truncate">{mediaLabel(o)}</span>
                      {i === 0 && <Badge variant="secondary" className="text-[10px]">newest</Badge>}
                      {o.path === p.output && <Badge variant="outline" className="text-[10px]">current</Badge>}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : <EmptyState className="py-4">No assembled output yet.</EmptyState>}
          </div>

          <div className="space-y-2">
            <div className="flex items-baseline justify-between"><Label htmlFor={`t-${pid}`}>Title</Label>
              <span className={cn("text-xs tabular-nums text-muted-foreground", form.title.length > TITLE_MAX && "text-destructive")}>{form.title.length}/{TITLE_MAX}</span></div>
            <Input id={`t-${pid}`} value={form.title} placeholder={p.story?.title ?? "Episode title"} onChange={(e) => set("title", e.target.value)} />
          </div>
          <div className="space-y-2">
            <div className="flex items-baseline justify-between"><Label htmlFor={`c-${pid}`}>Caption</Label>
              <span className={cn("text-xs tabular-nums text-muted-foreground", form.caption.length > CAPTION_MAX && "text-destructive")}>{form.caption.length}/{CAPTION_MAX}</span></div>
            <Textarea id={`c-${pid}`} rows={4} value={form.caption} placeholder={p.story?.logline ?? "Hook your viewers…"} onChange={(e) => set("caption", e.target.value)} />
          </div>
          <div className="space-y-2">
            <Label htmlFor={`h-${pid}`}>Hashtags</Label>
            <HashtagInput id={`h-${pid}`} value={form.hashtags} onChange={(v) => set("hashtags", v)} disabled={locked} />
          </div>

          <Separator />

          <div className="space-y-3">
            <div className="flex items-baseline justify-between gap-2">
              <Label>Trim</Label>
              <span className="text-xs text-muted-foreground tabular-nums">
                {duration ? `${r1(keep)}s of ${r1(duration)}s` : "source length unknown"}
              </span>
            </div>
            {duration > 0 && (
              <Slider min={0} max={r1(duration)} step={0.1} minStepsBetweenThumbs={10} disabled={locked}
                value={[Math.min(form.trim_start, duration), Math.max(0, duration - form.trim_end)]}
                onValueChange={([a, b]) => {
                  if (a !== form.trim_start) seek(a); else seek(Math.max(0, b - 1));
                  setForm((f) => ({ ...f, trim_start: r1(a), trim_end: r1(Math.max(0, duration - b)) }));
                }} />
            )}
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1">
                <Label htmlFor={`ts-${pid}`} className="text-xs text-muted-foreground">Cut from start (s)</Label>
                <Input id={`ts-${pid}`} type="number" inputMode="decimal" min={0} step={0.1} value={form.trim_start}
                  onChange={(e) => set("trim_start", Math.max(0, r1(+e.target.value || 0)))} />
              </div>
              <div className="space-y-1">
                <Label htmlFor={`te-${pid}`} className="text-xs text-muted-foreground">Cut from end (s)</Label>
                <Input id={`te-${pid}`} type="number" inputMode="decimal" min={0} step={0.1} value={form.trim_end}
                  onChange={(e) => set("trim_end", Math.max(0, r1(+e.target.value || 0)))} />
              </div>
            </div>
            {duration > 0 && keep < 1 && <div className="text-xs text-destructive">Trim leaves almost nothing of the video.</div>}
          </div>

          <div className="space-y-3">
            <div className="flex items-center justify-between gap-3">
              <div><Label htmlFor={`ic-${pid}`}>Intro card</Label><div className="text-xs text-muted-foreground">Series title + episode number at the start</div></div>
              <Switch id={`ic-${pid}`} checked={form.intro_card} onCheckedChange={(v) => set("intro_card", v)} />
            </div>
            <div className="flex items-center justify-between gap-3">
              <div><Label htmlFor={`oc-${pid}`}>Outro card</Label><div className="text-xs text-muted-foreground">Closing text at the end</div></div>
              <Switch id={`oc-${pid}`} checked={form.outro_card} onCheckedChange={(v) => set("outro_card", v)} />
            </div>
            {form.outro_card && (
              <Input aria-label="Outro text" value={form.outro_text} placeholder="To be continued…" onChange={(e) => set("outro_text", e.target.value)} />
            )}
          </div>

          <Separator />

          <div className="space-y-2">
            <Label>Thumbnail</Label>
            {thumbs.length ? <ThumbnailPicker projectId={pid} options={thumbs} value={form.thumbnail} onChange={(v) => set("thumbnail", v)} disabled={locked} />
              : <div className="text-sm text-muted-foreground">No keyframes yet; the first frame will be used.</div>}
          </div>

          <div className="flex items-center justify-between gap-3 rounded-lg border p-3">
            <div><Label htmlFor={`rd-${pid}`}>Ready to post</Label><div className="text-xs text-muted-foreground">Marks the episode done for the package</div></div>
            <Switch id={`rd-${pid}`} checked={form.ready} onCheckedChange={(v) => set("ready", v)} />
          </div>
        </fieldset>
      </div>

      <div className="grid items-start gap-4 @3xl:grid-cols-2">
        <Card className="gap-3 py-4">
          <CardHeader className="px-4"><CardTitle className="text-base">Readiness checks</CardTitle></CardHeader>
          <CardContent className="px-4"><ChecksList checks={data.checks} projectId={pid} /></CardContent>
        </Card>
        <Card className="gap-3 py-4">
          <Collapsible>
            <CardHeader className="px-4">
              <CollapsibleTrigger asChild>
                <button type="button" className="group flex w-full items-center justify-between gap-2 text-left">
                  <div>
                    <CardTitle className="text-base">Cleanup files</CardTitle>
                    <CardDescription>Old renders, unused keyframes and clips</CardDescription>
                  </div>
                  <ChevronDown className="size-4 shrink-0 transition-transform group-data-[state=open]:rotate-180" />
                </button>
              </CollapsibleTrigger>
            </CardHeader>
            <CollapsibleContent>
              <CardContent className="px-4 pt-3"><CleanupPanel kind="project" id={pid} /></CardContent>
            </CollapsibleContent>
          </Collapsible>
        </Card>
      </div>
    </div>
  );
}
