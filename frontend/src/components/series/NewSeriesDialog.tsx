import { ReactNode, useState } from "react";
import { LoaderCircle, Sparkles } from "lucide-react";
import { api, SeriesCreate } from "@/api";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { navigate } from "@/lib/router";
import { Field, GenreField, NumberSlider, StyleToggle, toastError, VideoModeRadio } from "./shared";

const EMPTY: SeriesCreate = { premise: "", genre: "romance", style: "realistic", episode_count: 8, episode_seconds: 60, video_mode: "wan5b" };

/** Create a series, start writing its bible, open it. */
export function NewSeriesDialog({ trigger }: { trigger: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState<SeriesCreate>(EMPTY);
  const [busy, setBusy] = useState(false);
  const set = <K extends keyof SeriesCreate>(k: K, v: SeriesCreate[K]) => setF((p) => ({ ...p, [k]: v }));

  const submit = async () => {
    setBusy(true);
    try {
      const s = await api.createSeries({ ...f, premise: f.premise.trim(), genre: f.genre.trim() || "romance" });
      try { await api.runSeries(s.id, "outline"); } catch (e) { toastError(e); }
      setOpen(false);
      setF(EMPTY);
      navigate(`series/${s.id}`);
    } catch (e) { toastError(e); } finally { setBusy(false); }
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>{trigger}</DialogTrigger>
      <DialogContent className="max-h-[90svh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>New series</DialogTitle>
          <DialogDescription>
            The AI writes a series bible: title, characters and a plan for every episode. Then you create the episodes one by one.
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-4">
          <Field label="Premise" htmlFor="ns-premise">
            <Textarea id="ns-premise" rows={4} value={f.premise} onChange={(e) => set("premise", e.target.value)}
              placeholder="A cleaning lady finds out the cold CEO she works for is the boy she saved ten years ago…" />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Genre" htmlFor="ns-genre"><GenreField id="ns-genre" value={f.genre} onChange={(v) => set("genre", v)} /></Field>
            <Field label="Style"><StyleToggle value={f.style} onChange={(v) => set("style", v)} /></Field>
          </div>
          <Field label="Episodes" htmlFor="ns-count" hint="You can plan more episodes later.">
            <NumberSlider id="ns-count" min={1} max={60} value={f.episode_count} onChange={(v) => set("episode_count", v)} />
          </Field>
          <Field label="Episode length" htmlFor="ns-secs">
            <NumberSlider id="ns-secs" min={15} max={180} step={5} unit="s" value={f.episode_seconds} onChange={(v) => set("episode_seconds", v)} />
          </Field>
          <Field label="Default video mode" hint="Each episode can override it.">
            <VideoModeRadio id="ns-vm" value={f.video_mode} onChange={(v) => set("video_mode", v)} />
          </Field>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
          <Button disabled={busy || !f.premise.trim()} onClick={submit}>
            {busy ? <LoaderCircle className="animate-spin" /> : <Sparkles />} Create &amp; write bible
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
