import { useEffect, useState } from "react";
import { Info, LoaderCircle, ScrollText } from "lucide-react";
import { api, SeriesDetail, VideoMode } from "@/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { navigate } from "@/lib/router";
import { Field, NumberSlider, toastError, VideoModeRadio } from "./shared";

/** Create episode `number` from the storyline, start its script, open it. Open while `number` is set. */
export function CreateEpisodeDialog({ series, number, onClose }: { series: SeriesDetail; number: number | null; onClose: () => void }) {
  const [mode, setMode] = useState<VideoMode>(series.video_mode);
  const [secs, setSecs] = useState(series.episode_seconds);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (number != null) { setMode(series.video_mode); setSecs(series.episode_seconds); }
  }, [number]); // reset only when the dialog opens for a new episode

  const plan = series.storyline.find((p) => p.number === number);
  const created = new Set(series.episodes.map((e) => e.number));
  const missing = number == null ? [] : series.storyline.map((p) => p.number).filter((n) => n < number && !created.has(n));

  const submit = async () => {
    if (number == null) return;
    setBusy(true);
    try {
      const ep = await api.createEpisode(series.id, { number, video_mode: mode, target_seconds: secs });
      try { await api.run(ep.id, "script"); } catch (e) { toastError(e); }
      onClose();
      navigate(`episode/${ep.id}`);
    } catch (e) { toastError(e); } finally { setBusy(false); }
  };

  return (
    <Dialog open={number != null} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90svh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Create EP {number}{plan ? `: ${plan.title}` : ""}</DialogTitle>
          <DialogDescription className="line-clamp-4">{plan?.synopsis}</DialogDescription>
        </DialogHeader>
        {missing.length > 0 && (
          <Alert>
            <Info />
            <AlertDescription>
              EP {missing.join(", ")} {missing.length === 1 ? "isn't" : "aren't"} created yet. Scripts recap earlier episodes,
              so creating them in order gives better continuity.
            </AlertDescription>
          </Alert>
        )}
        <div className="grid gap-4">
          <Field label="Video mode"><VideoModeRadio id="ce-vm" value={mode} onChange={setMode} /></Field>
          <Field label="Length" htmlFor="ce-secs">
            <NumberSlider id="ce-secs" min={15} max={180} step={5} unit="s" value={secs} onChange={setSecs} />
          </Field>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button disabled={busy || number == null} onClick={submit}>
            {busy ? <LoaderCircle className="animate-spin" /> : <ScrollText />} Create &amp; write script
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
