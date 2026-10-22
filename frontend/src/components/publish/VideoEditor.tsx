// Simple video editor for one episode: clips (cut, trim, reorder, speed/slow-mo, filter, transition,
// freeze ending) and text overlays over the assembled cut, previewed in the browser and rendered with ffmpeg.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft, ArrowRight, Captions, Copy, Film, LoaderCircle, Pause, Play, Plus, RotateCcw, Save,
  Scissors, Snowflake, Trash2, Type, Wand2,
} from "lucide-react";
import { toast } from "sonner";
import {
  api, Edit, EditClip, EditText, EditView, fileUrl, FilterPreset, TextPosition, TextStyle, Transition,
} from "@/api";
import { ConfirmButton, errText, Field } from "@/components/series/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ScrollArea, ScrollBar } from "@/components/ui/scroll-area";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { Slider } from "@/components/ui/slider";
import { Switch } from "@/components/ui/switch";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { cn } from "@/lib/utils";

const FILTERS: { value: FilterPreset; label: string; css: string }[] = [
  { value: "none", label: "None", css: "" },
  { value: "bw", label: "Black & white", css: "grayscale(1) contrast(1.1)" },
  { value: "warm", label: "Warm", css: "sepia(0.25) saturate(1.1)" },
  { value: "cool", label: "Cool", css: "hue-rotate(-12deg) saturate(0.95) brightness(1.02)" },
  { value: "vintage", label: "Vintage", css: "sepia(0.45) contrast(0.9)" },
  { value: "dramatic", label: "Dramatic", css: "contrast(1.25) saturate(0.85)" },
  { value: "vivid", label: "Vivid", css: "saturate(1.35) contrast(1.08)" },
  { value: "faded", label: "Faded (colour drains)", css: "saturate(0.35)" },
];
const TRANSITIONS: { value: Transition; label: string }[] = [
  { value: "cut", label: "Cut" }, { value: "fade", label: "Fade through black" }, { value: "crossfade", label: "Crossfade" },
  { value: "white_flash", label: "White flash" }, { value: "slide_left", label: "Slide left" },
  { value: "slide_up", label: "Slide up" }, { value: "zoom", label: "Zoom in" },
];
const SPEEDS = ["0.25", "0.5", "0.75", "1", "1.5", "2"];
const STYLES: { value: TextStyle; label: string }[] = [
  { value: "caption", label: "Caption" }, { value: "title", label: "Title (gold)" },
  { value: "name", label: "Name tag" }, { value: "big", label: "Big centre" },
];
const POSITIONS: { value: TextPosition; label: string }[] = [
  { value: "top", label: "Top" }, { value: "middle", label: "Middle" }, { value: "bottom", label: "Bottom" },
  { value: "lower_third", label: "Lower third" },
];
const OVERLAY_POS: Record<TextPosition, string> = {
  top: "top-[8%] inset-x-3 text-center", middle: "top-1/2 -translate-y-1/2 inset-x-3 text-center",
  bottom: "bottom-[24%] inset-x-3 text-center", lower_third: "bottom-[20%] left-3 text-left",
};
const OVERLAY_STYLE: Record<TextStyle, string> = {
  caption: "text-sm font-bold bg-black/55 px-2 py-0.5 rounded", title: "text-2xl font-black text-amber-300 drop-shadow",
  name: "text-sm font-bold bg-black/65 px-3 py-1 rounded-sm", big: "text-3xl font-black drop-shadow",
};

const uid = () => Math.random().toString(36).slice(2, 10);
const r2 = (n: number) => Math.round(n * 100) / 100;
const fmt = (s: number) => `${r2(s).toFixed(1)}s`;

// ---- timeline math (mirrors backend/app/editor.py) ----
const clipLen = (c: EditClip) => (c.src_out - c.src_in) / c.speed + c.freeze_s;
const overlapOf = (prev: number, cur: number, c: EditClip) =>
  c.transition === "cut" ? 0 : Math.min(c.transition_s, prev / 2, cur / 2);
function layout(clips: EditClip[]) {
  const out: { c: EditClip; start: number; len: number }[] = [];
  let t = 0, prev: number | null = null;
  for (const c of clips) {
    const len = clipLen(c);
    const start = t - (prev == null ? 0 : overlapOf(prev, len, c));
    out.push({ c, start, len });
    t = start + len; prev = len;
  }
  return out;
}
function mapCaptions(caps: [number, number, string][], clips: EditClip[]) {
  const out: [number, number, string][] = [];
  for (const { c, start } of layout(clips)) {
    for (const [s, e, text] of caps) {
      const s2 = Math.max(s, c.src_in), e2 = Math.min(e, c.src_out);
      if (e2 - s2 >= 0.15) out.push([start + (s2 - c.src_in) / c.speed, start + (e2 - c.src_in) / c.speed, text]);
    }
  }
  return out.sort((a, b) => a[0] - b[0]);
}

export function VideoEditor({ pid, busy, onRendered }: { pid: string; busy: boolean; onRendered?: () => void }) {
  const [view, setView] = useState<EditView | null>(null);
  const [edit, setEdit] = useState<Edit | null>(null);
  const [dirty, setDirty] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [sel, setSel] = useState(0);
  const [selText, setSelText] = useState<string | null>(null);
  const [working, setWorking] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [tl, setTl] = useState(0);
  const video = useRef<HTMLVideoElement>(null);
  const idx = useRef(0);
  const freezeTimer = useRef<number | undefined>(undefined);

  const load = useCallback(() => {
    api.getEdit(pid).then((v) => { setView(v); setEdit(v.edit); setDirty(false); setErr(null); })
      .catch((e) => setErr(errText(e)));
  }, [pid]);
  useEffect(load, [load]);

  const lay = useMemo(() => (edit ? layout(edit.clips) : []), [edit]);
  const total = lay.length ? lay[lay.length - 1].start + lay[lay.length - 1].len : 0;
  const caps = useMemo(() => (edit?.captions && view ? mapCaptions(view.source_captions, edit.clips) : []),
    [edit, view]);

  const change = (fn: (e: Edit) => void) => {
    setEdit((e) => { if (!e) return e; const n = structuredClone(e); fn(n); return n; });
    setDirty(true);
  };
  const setClip = (i: number, patch: Partial<EditClip>) => change((e) => { Object.assign(e.clips[i], patch); });
  const setText = (id: string, patch: Partial<EditText>) =>
    change((e) => { const t = e.texts.find((x) => x.id === id); if (t) Object.assign(t, patch); });

  // ---- preview playback: plays the clips in order at their speed, holding freezes ----
  const stop = useCallback(() => {
    window.clearTimeout(freezeTimer.current);
    freezeTimer.current = undefined;
    video.current?.pause();
    setPlaying(false);
  }, []);
  const seekClip = (i: number, at?: number) => {
    const v = video.current, c = edit?.clips[i];
    if (!v || !c) return;
    idx.current = i;
    v.currentTime = at ?? c.src_in;
    v.playbackRate = c.speed;
    v.muted = c.mute;
  };
  const play = () => {
    if (!edit) return;
    seekClip(sel);
    setPlaying(true);
    video.current?.play().catch(() => setPlaying(false));
  };
  const onTime = () => {
    const v = video.current;
    if (!v || !edit) return;
    const i = idx.current, c = edit.clips[i], l = lay[i];
    if (!c || !l) return;
    setTl(l.start + Math.max(0, v.currentTime - c.src_in) / c.speed);
    if (!playing || v.currentTime < c.src_out - 0.04) return;
    const next = () => {
      if (i + 1 >= edit.clips.length) { stop(); return; }
      seekClip(i + 1);
      setSel(i + 1);
      v.play().catch(stop);
    };
    if (c.freeze_s > 0) {
      v.pause();
      window.clearTimeout(freezeTimer.current);
      freezeTimer.current = window.setTimeout(() => { freezeTimer.current = undefined; next(); }, c.freeze_s * 1000);
    } else {
      next();
    }
  };
  const scrub = (t: number) => {
    stop();
    const i = Math.max(0, lay.findIndex((l, j) => t < l.start + l.len || j === lay.length - 1));
    const l = lay[i];
    const at = Math.min(l.c.src_out, l.c.src_in + Math.max(0, t - l.start) * l.c.speed);
    setSel(i);
    seekClip(i, at);
    setTl(t);
  };
  useEffect(() => () => window.clearTimeout(freezeTimer.current), []);

  // ---- clip actions ----
  const split = () => {
    const v = video.current, c = edit?.clips[sel];
    if (!v || !c) return;
    const s = v.currentTime;
    if (s <= c.src_in + 0.2 || s >= c.src_out - 0.2) { toast.error("Move the playhead inside the selected clip first"); return; }
    change((e) => {
      const a = e.clips[sel];
      const b: EditClip = { ...a, id: uid(), src_in: r2(s), transition: "cut" };
      a.src_out = r2(s); a.freeze_s = 0;
      e.clips.splice(sel + 1, 0, b);
    });
  };
  const move = (d: -1 | 1) => {
    const j = sel + d;
    if (!edit || j < 0 || j >= edit.clips.length) return;
    change((e) => { [e.clips[sel], e.clips[j]] = [e.clips[j], e.clips[sel]]; });
    setSel(j);
  };
  const duplicate = () => change((e) => { e.clips.splice(sel + 1, 0, { ...e.clips[sel], id: uid() }); });
  const remove = () => {
    if (!edit || edit.clips.length < 2) return;
    change((e) => { e.clips.splice(sel, 1); });
    setSel((i) => Math.max(0, i - 1));
  };
  const addText = () => {
    const id = uid();
    const start = r2(Math.min(tl, Math.max(0, total - 0.5)));
    change((e) => { e.texts.push({ id, text: "New text", start, end: r2(Math.min(total, start + 2)), style: "caption", position: "bottom" }); });
    setSelText(id);
  };

  // ---- save / render ----
  const save = async () => {
    if (!edit) return false;
    setWorking(true);
    try { const v = await api.saveEdit(pid, edit); setView(v); setEdit(v.edit); setDirty(false); return true; }
    catch (e) { toast.error(errText(e)); return false; } finally { setWorking(false); }
  };
  const render = async () => {
    if ((dirty || !view?.saved) && !(await save())) return;
    try { await api.renderEdit(pid); toast.success("Rendering the edit…"); onRendered?.(); }
    catch (e) { toast.error(errText(e)); }
  };
  const reset = async () => {
    stop();
    try { const v = await api.resetEdit(pid); setView(v); setEdit(v.edit); setDirty(false); setSel(0); }
    catch (e) { toast.error(errText(e)); }
  };

  if (err) {
    return (
      <Card className="gap-3 py-4">
        <CardHeader className="px-4"><CardTitle className="flex items-center gap-2 text-base"><Film className="size-4" /> Edit video</CardTitle>
          <CardDescription>{err}</CardDescription></CardHeader>
      </Card>
    );
  }
  if (!edit || !view) return <Skeleton className="h-96 w-full rounded-xl" />;

  const c = edit.clips[sel] ?? edit.clips[0];
  const filterCss = FILTERS.find((f) => f.value === c.filter)?.css ?? "";
  const activeTexts = edit.texts.filter((t) => tl >= t.start && tl < t.end);
  const activeCap = caps.find(([s, e]) => tl >= s && tl < e);
  const text = edit.texts.find((t) => t.id === selText);
  const pxPerS = 28;

  return (
    <Card className="gap-4 py-4">
      <CardHeader className="px-4">
        <CardTitle className="flex items-center gap-2 text-base"><Film className="size-4" /> Edit video</CardTitle>
        <CardDescription>
          Cut, trim, reorder, slow down, add filters, transitions and text. The rendered edit becomes the publish source.
        </CardDescription>
        <CardAction className="flex gap-1">
          <ConfirmButton size="sm" variant="ghost" disabled={busy || working} confirmLabel="Reset"
            title="Start over?" description="The edit goes back to one clip per shot of the latest assembled cut." onConfirm={reset}>
            <RotateCcw />
          </ConfirmButton>
        </CardAction>
      </CardHeader>
      <CardContent className="grid gap-4 px-4 lg:grid-cols-[minmax(0,320px)_1fr]">
        {/* preview */}
        <div className="grid content-start gap-2">
          <div className="relative mx-auto w-full max-w-[320px] overflow-hidden rounded-lg border bg-black">
            <video ref={video} src={fileUrl(pid, edit.source)} playsInline preload="metadata" onTimeUpdate={onTime}
              onPause={() => { if (!freezeTimer.current) setPlaying(false); }}
              className="aspect-[9/16] w-full object-cover" style={{ filter: filterCss }} />
            {activeTexts.map((t) => (
              <div key={t.id} className={cn("pointer-events-none absolute text-white", OVERLAY_POS[t.position], OVERLAY_STYLE[t.style])}>
                {t.text}
              </div>
            ))}
            {activeCap && (
              <div className="pointer-events-none absolute inset-x-3 bottom-[18%] text-center text-sm font-bold text-white [text-shadow:0_0_4px_#000]">
                {activeCap[2]}
              </div>
            )}
          </div>
          <div className="flex items-center gap-2">
            <Button size="icon" variant="secondary" aria-label={playing ? "Pause" : "Play"} onClick={playing ? stop : play}>
              {playing ? <Pause /> : <Play />}
            </Button>
            <Slider className="flex-1" min={0} max={Math.max(0.1, total)} step={0.05} value={[Math.min(tl, total)]}
              onValueChange={([t]) => scrub(t)} aria-label="Timeline position" />
            <span className="w-20 text-right font-mono text-xs text-muted-foreground">{fmt(tl)} / {fmt(total)}</span>
          </div>
          <p className="text-xs text-muted-foreground">Preview approximates filters; transitions show only in the render.</p>
        </div>

        {/* timeline + inspector */}
        <div className="grid min-w-0 content-start gap-3">
          <ScrollArea className="w-full rounded-lg border">
            <div className="flex gap-1 p-2">
              {lay.map(({ c: x, len }, i) => (
                <Button key={x.id} variant={i === sel ? "default" : "outline"} size="sm"
                  style={{ width: Math.max(64, len * pxPerS) }}
                  className="h-14 shrink-0 flex-col items-start justify-center gap-0.5 overflow-hidden px-2"
                  onClick={() => { stop(); setSel(i); seekClip(i); setTl(lay[i].start); }}>
                  <span className="flex w-full items-center gap-1 truncate text-xs font-semibold">
                    {x.transition !== "cut" && <Wand2 className="size-3" />}{x.label || `clip ${i + 1}`}
                  </span>
                  <span className="flex gap-1 text-[10px] opacity-80">
                    {fmt(len)}{x.speed !== 1 && ` · ${x.speed}x`}{x.freeze_s > 0 && <Snowflake className="size-3" />}
                    {x.filter !== "none" && ` · ${x.filter}`}
                  </span>
                </Button>
              ))}
            </div>
            <div className="flex flex-wrap gap-1 px-2 pb-2">
              {edit.texts.map((t) => (
                <Badge key={t.id} variant={t.id === selText ? "default" : "secondary"} className="cursor-pointer"
                  onClick={() => { setSelText(t.id); scrub(t.start); }}>
                  <Type className="size-3" /> {t.text.slice(0, 16)} · {fmt(t.start)}
                </Badge>
              ))}
            </div>
            <ScrollBar orientation="horizontal" />
          </ScrollArea>

          <div className="flex flex-wrap gap-1">
            <Button size="sm" variant="outline" onClick={split}><Scissors /> Split at playhead</Button>
            <Button size="icon-sm" variant="outline" aria-label="Move left" disabled={sel === 0} onClick={() => move(-1)}><ArrowLeft /></Button>
            <Button size="icon-sm" variant="outline" aria-label="Move right" disabled={sel >= edit.clips.length - 1} onClick={() => move(1)}><ArrowRight /></Button>
            <Button size="icon-sm" variant="outline" aria-label="Duplicate clip" onClick={duplicate}><Copy /></Button>
            <Button size="icon-sm" variant="outline" aria-label="Delete clip" disabled={edit.clips.length < 2} onClick={remove}><Trash2 /></Button>
            <Button size="sm" variant="outline" onClick={addText}><Plus /> Text</Button>
          </div>

          <div className="grid gap-3 rounded-lg border p-3 sm:grid-cols-2">
            <Field label={`Trim ${fmt(c.src_in)} – ${fmt(c.src_out)} of the source`} className="sm:col-span-2">
              <Slider min={0} max={view.source_duration} step={0.05} value={[c.src_in, c.src_out]} minStepsBetweenThumbs={4}
                onValueChange={([a, b]) => { setClip(sel, { src_in: r2(a), src_out: r2(b) }); seekClip(sel, a); }} />
            </Field>
            <Field label="Speed">
              <ToggleGroup type="single" variant="outline" size="sm" value={String(c.speed)} className="w-full"
                onValueChange={(v) => v && setClip(sel, { speed: Number(v) })}>
                {SPEEDS.map((s) => <ToggleGroupItem key={s} value={s} className="flex-1 text-xs">{s}x</ToggleGroupItem>)}
              </ToggleGroup>
            </Field>
            <Field label="Filter">
              <Select value={c.filter} onValueChange={(v) => setClip(sel, { filter: v as FilterPreset })}>
                <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent>{FILTERS.map((f) => <SelectItem key={f.value} value={f.value}>{f.label}</SelectItem>)}</SelectContent>
              </Select>
            </Field>
            <Field label="Transition into this clip">
              <Select value={c.transition} disabled={sel === 0} onValueChange={(v) => setClip(sel, { transition: v as Transition })}>
                <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent>{TRANSITIONS.map((t) => <SelectItem key={t.value} value={t.value}>{t.label}</SelectItem>)}</SelectContent>
              </Select>
            </Field>
            <Field label={`Transition length ${fmt(c.transition_s)}`}>
              <Slider min={0.1} max={2} step={0.1} value={[c.transition_s]} disabled={c.transition === "cut" || sel === 0}
                onValueChange={([v]) => setClip(sel, { transition_s: r2(v) })} />
            </Field>
            <Field label={`Freeze last frame ${fmt(c.freeze_s)}`} hint="Cliffhanger: freeze + 'Faded' filter.">
              <Slider min={0} max={5} step={0.25} value={[c.freeze_s]} onValueChange={([v]) => setClip(sel, { freeze_s: r2(v) })} />
            </Field>
            <div className="flex items-center gap-2 self-end pb-1">
              <Switch id="ve-mute" checked={c.mute} onCheckedChange={(v) => setClip(sel, { mute: v })} />
              <label htmlFor="ve-mute" className="text-sm">Mute this clip</label>
            </div>
          </div>

          {text && (
            <div className="grid gap-3 rounded-lg border p-3 sm:grid-cols-2">
              <Field label="Text" className="sm:col-span-2">
                <Input value={text.text} onChange={(e) => setText(text.id, { text: e.target.value })} />
              </Field>
              <Field label="Style">
                <Select value={text.style} onValueChange={(v) => setText(text.id, { style: v as TextStyle })}>
                  <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                  <SelectContent>{STYLES.map((s) => <SelectItem key={s.value} value={s.value}>{s.label}</SelectItem>)}</SelectContent>
                </Select>
              </Field>
              <Field label="Position">
                <Select value={text.position} onValueChange={(v) => setText(text.id, { position: v as TextPosition })}>
                  <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                  <SelectContent>{POSITIONS.map((p) => <SelectItem key={p.value} value={p.value}>{p.label}</SelectItem>)}</SelectContent>
                </Select>
              </Field>
              <Field label={`On screen ${fmt(text.start)} – ${fmt(text.end)}`} className="sm:col-span-2">
                <Slider min={0} max={Math.max(0.5, total)} step={0.05} value={[text.start, text.end]} minStepsBetweenThumbs={4}
                  onValueChange={([a, b]) => setText(text.id, { start: r2(a), end: r2(b) })} />
              </Field>
              <Button size="sm" variant="ghost" className="w-fit text-destructive"
                onClick={() => { change((e) => { e.texts = e.texts.filter((t) => t.id !== text.id); }); setSelText(null); }}>
                <Trash2 /> Remove text
              </Button>
            </div>
          )}

          <Separator />
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex items-center gap-2">
              <Switch id="ve-caps" checked={edit.captions} onCheckedChange={(v) => change((e) => { e.captions = v; })} />
              <label htmlFor="ve-caps" className="flex items-center gap-1 text-sm"><Captions className="size-4" /> Dialogue captions</label>
            </div>
            <div className="ml-auto flex gap-2">
              <Button size="sm" variant="outline" disabled={!dirty || working || busy} onClick={save}>
                {working ? <LoaderCircle className="animate-spin" /> : <Save />} Save
              </Button>
              <Button size="sm" disabled={working || busy} onClick={render}><Film /> Render edit</Button>
            </div>
          </div>
          {edit.output && (
            <p className="text-xs text-muted-foreground">
              Last render: <a className="underline" href={fileUrl(pid, edit.output)} target="_blank" rel="noreferrer">{edit.output}</a> (now the publish source)
            </p>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
