import { ReactNode, useState } from "react";
import { LoaderCircle, Play, ScrollText } from "lucide-react";
import { api, EMPTY_BRIEF, Format, ProjectCreate, Stage } from "@/api";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { navigate } from "@/lib/router";
import {
  BriefFields, Field, FormatField, GenreField, genresFor, NumberSlider, StyleToggle, toastError, VideoModeRadio,
} from "./shared";

const EMPTY: ProjectCreate = { premise: "", genre: "romance", style: "realistic", target_seconds: 60, video_mode: "wan5b" };

/** The old single-drama form: create a standalone project, then write the script or run everything. */
export function NewDramaDialog({ trigger }: { trigger: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState<ProjectCreate>(EMPTY);
  const [busy, setBusy] = useState<Stage | null>(null);
  const set = <K extends keyof ProjectCreate>(k: K, v: ProjectCreate[K]) => setF((p) => ({ ...p, [k]: v }));
  const fmt = f.format ?? "drama";
  const setFormat = (v: Format) => setF((p) => ({
    ...p, format: v, genre: genresFor(v)[0], brief: v === "ad" ? (p.brief ?? EMPTY_BRIEF) : null,
  }));

  const submit = async (stage: Stage) => {
    setBusy(stage);
    try {
      const p = await api.create({ ...f, premise: f.premise.trim(), genre: f.genre.trim() || "romance" });
      try { await api.run(p.id, stage); } catch (e) { toastError(e); }
      setOpen(false);
      setF(EMPTY);
      navigate(`episode/${p.id}`);
    } catch (e) { toastError(e); } finally { setBusy(null); }
  };

  const ok = !!f.premise.trim() && !busy;
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>{trigger}</DialogTrigger>
      <DialogContent className="max-h-[90svh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>New single drama</DialogTitle>
          <DialogDescription>A one-off short drama without a series.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-4">
          <Field label="Format" htmlFor="nd-format"><FormatField id="nd-format" value={fmt} onChange={setFormat} /></Field>
          <Field label={fmt === "ad" ? "Idea for the ad" : fmt === "documentary" ? "Topic + your notes / facts" : "Premise"} htmlFor="nd-premise">
            <Textarea id="nd-premise" rows={4} value={f.premise} onChange={(e) => set("premise", e.target.value)}
              placeholder="A bride is humiliated at her wedding, then reveals she owns the groom's company…" />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Genre" htmlFor="nd-genre"><GenreField key={fmt} id="nd-genre" options={genresFor(fmt)} value={f.genre} onChange={(v) => set("genre", v)} /></Field>
            <Field label="Style"><StyleToggle value={f.style} onChange={(v) => set("style", v)} /></Field>
          </div>
          {fmt === "ad" && f.brief && (
            <div className="grid gap-2 rounded-lg border p-3">
              <p className="text-sm font-medium">Product brief</p>
              <BriefFields idPrefix="nd-brief" value={f.brief} onChange={(b) => set("brief", b)} />
              <p className="text-xs text-muted-foreground">Add product photos and the logo after creating (Product tab).</p>
            </div>
          )}
          <Field label="Length" htmlFor="nd-secs">
            <NumberSlider id="nd-secs" min={15} max={180} step={5} unit="s" value={f.target_seconds} onChange={(v) => set("target_seconds", v)} />
          </Field>
          <Field label="Video mode">
            <VideoModeRadio id="nd-vm" value={f.video_mode} onChange={(v) => set("video_mode", v)} />
          </Field>
        </div>
        <DialogFooter>
          <Button variant="outline" disabled={!ok} onClick={() => submit("script")}>
            {busy === "script" ? <LoaderCircle className="animate-spin" /> : <ScrollText />} Write script first
          </Button>
          <Button disabled={!ok} onClick={() => submit("all")}>
            {busy === "all" ? <LoaderCircle className="animate-spin" /> : <Play />} Generate everything
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
