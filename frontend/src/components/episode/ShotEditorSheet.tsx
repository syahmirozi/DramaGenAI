import { LoaderCircle, Mic, RefreshCw, Save } from "lucide-react";
import { fileUrl, Project, Shot } from "@/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Separator } from "@/components/ui/separator";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Textarea } from "@/components/ui/textarea";
import { Field } from "@/components/series/shared";
import { EditFn, findShot, RunFn } from "./story";

/** Bottom sheet to edit one shot's visual, motion and dialogue (edits go to the page draft). */
export function ShotEditorSheet({ open, project, shot, names, busy, dirty, saving, run, edit, save, onClose }:
  { open: boolean; project: Project; shot: Shot | null; names: Record<string, string>; busy: boolean; dirty: boolean; saving: boolean;
    run: RunFn; edit: EditFn; save: () => void; onClose: () => void }) {
  const ai = project.video_mode !== "kenburns";
  const setShot = (fn: (s: Shot) => void) => edit((st) => { const s = shot && findShot(st, shot.id); if (s) fn(s); });
  return (
    <Sheet open={open && !!shot} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="bottom" className="max-h-[88svh] overflow-y-auto rounded-t-2xl">
        {shot && (
          <div className="mx-auto w-full max-w-2xl space-y-4 px-4 pb-6">
            <SheetHeader className="px-0 pb-0">
              <SheetTitle>Edit {shot.id}</SheetTitle>
              <SheetDescription>
                {shot.shot_type} · {shot.duration_s}s · {shot.characters.map((c) => names[c] ?? c).join(", ") || "no one"}
              </SheetDescription>
            </SheetHeader>
            <div className="flex gap-3">
              {shot.keyframe && (
                <img src={fileUrl(project.id, shot.keyframe)} alt="" className="hidden w-24 shrink-0 rounded-md object-cover sm:block" />
              )}
              <div className="grid flex-1 gap-3">
                <Field label="Visual" hint="Changing it takes effect when you regenerate the image.">
                  <Textarea rows={4} value={shot.visual} onChange={(e) => setShot((s) => { s.visual = e.target.value; })} />
                </Field>
                <Field label="Motion">
                  <Textarea rows={2} value={shot.motion} onChange={(e) => setShot((s) => { s.motion = e.target.value; })} />
                </Field>
              </div>
            </div>
            {shot.dialogue.length > 0 && (
              <>
                <Separator />
                <div className="space-y-3">
                  <h4 className="text-sm font-semibold">Dialogue</h4>
                  {shot.dialogue.map((ln, i) => (
                    <div key={i} className="grid gap-1.5">
                      <div className="text-sm"><span className="font-medium text-primary">{names[ln.character_id] ?? ln.character_id}</span>
                        <span className="text-muted-foreground"> ({ln.emotion})</span></div>
                      <Input value={ln.text} onChange={(e) => setShot((s) => {
                        const l = s.dialogue[i];
                        l.text = e.target.value; l.audio = null; l.audio_s = null;
                      })} />
                      {ln.audio && <audio src={fileUrl(project.id, ln.audio)} controls preload="none" className="h-9 w-full" />}
                    </div>
                  ))}
                </div>
              </>
            )}
            <Separator />
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="outline" disabled={busy} onClick={() => run("keyframes", { shot_ids: [shot.id] })}><RefreshCw /> Image</Button>
              {ai && <Button size="sm" variant="outline" disabled={busy || !shot.keyframe} onClick={() => run("clips", { shot_ids: [shot.id] })}><RefreshCw /> Clip</Button>}
              <Button size="sm" variant="outline" disabled={busy || shot.dialogue.length === 0} onClick={() => run("voices", { shot_ids: [shot.id] })}><Mic /> Voice</Button>
              <span className="flex-1" />
              {dirty && (
                <Button size="sm" disabled={busy || saving} onClick={save}>
                  {saving ? <LoaderCircle className="animate-spin" /> : <Save />} Save edits
                </Button>
              )}
              <Button size="sm" variant="secondary" onClick={onClose}>Done</Button>
            </div>
            {busy && <p className="text-xs text-muted-foreground">A job is running; regenerate and save unlock when it finishes.</p>}
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}
