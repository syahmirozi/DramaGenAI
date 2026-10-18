import { useState } from "react";
import { Film, Mic, Pencil, Play, RefreshCw } from "lucide-react";
import { fileUrl, Project, Shot } from "@/api";
import { AspectRatio } from "@/components/ui/aspect-ratio";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { RunFn } from "./story";

export const QC_MIN = 6;  // mirrors config.QC_MIN_SCORE

/** One storyboard shot: keyframe or clip (tap to play), QC badge, dialogue preview, regenerate actions. */
export function ShotCard({ project, shot: sh, names, busy, run, onEdit }:
  { project: Project; shot: Shot; names: Record<string, string>; busy: boolean; run: RunFn; onEdit: () => void }) {
  const [playing, setPlaying] = useState(false);
  const ai = project.video_mode !== "kenburns";
  const showClip = ai && !!sh.clip;
  return (
    <Card className="gap-0 overflow-hidden py-0">
      <AspectRatio ratio={9 / 16} className="relative bg-muted">
        {showClip ? (
          <>
            <video src={fileUrl(project.id, sh.clip)} poster={fileUrl(project.id, sh.keyframe)} loop muted playsInline preload="none"
              className="size-full cursor-pointer object-cover"
              onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)}
              onMouseEnter={(e) => { e.currentTarget.play().catch(() => {}); }}
              onMouseLeave={(e) => e.currentTarget.pause()}
              onClick={(e) => { const v = e.currentTarget; if (v.paused) v.play().catch(() => {}); else v.pause(); }} />
            {!playing && (
              <span className="pointer-events-none absolute inset-0 flex items-center justify-center">
                <span className="rounded-full bg-black/55 p-2.5 text-white"><Play className="size-5 fill-current" /></span>
              </span>
            )}
          </>
        ) : sh.keyframe ? (
          <img src={fileUrl(project.id, sh.keyframe)} alt={sh.id} loading="lazy" className="size-full object-cover" />
        ) : (
          <div className="flex size-full items-center justify-center p-2 text-center text-xs text-muted-foreground">{sh.shot_type}</div>
        )}
        <div className="pointer-events-none absolute inset-x-1.5 top-1.5 flex items-start justify-between gap-1">
          {showClip ? (
            <Badge className="bg-black/60 text-white"><Film />{sh.clip_model ?? "clip"}</Badge>
          ) : <span />}
          {sh.qc_score != null && (
            <Popover>
              <PopoverTrigger asChild>
                <Badge asChild variant={sh.qc_score < QC_MIN ? "destructive" : "secondary"} className="pointer-events-auto cursor-pointer">
                  <button type="button" aria-label="Quality check notes">QC {sh.qc_score}</button>
                </Badge>
              </PopoverTrigger>
              <PopoverContent className="w-64 text-sm">
                <div className="mb-1 font-medium">Quality check: {sh.qc_score}/10</div>
                <p className="text-muted-foreground">{sh.qc_notes || "No notes."}</p>
              </PopoverContent>
            </Popover>
          )}
        </div>
      </AspectRatio>

      <div className="flex flex-1 flex-col gap-1.5 p-2.5">
        <div className="text-xs"><span className="font-semibold">{sh.id}</span> · {sh.shot_type} · {sh.duration_s}s</div>
        <div className="truncate text-xs text-muted-foreground">{sh.characters.map((c) => names[c] ?? c).join(", ") || "no one"}</div>
        {sh.dialogue.length > 0 && (
          <div className="space-y-0.5 text-xs">
            {sh.dialogue.map((ln, i) => (
              <p key={i} className="line-clamp-3"><span className="font-semibold text-primary">{names[ln.character_id] ?? ln.character_id}:</span> {ln.text}</p>
            ))}
          </div>
        )}
        <div className="mt-auto flex flex-wrap gap-1 pt-1">
          <Button size="xs" variant="secondary" onClick={onEdit}><Pencil /> Edit</Button>
          <Button size="xs" variant="outline" disabled={busy} onClick={() => run("keyframes", { shot_ids: [sh.id] })}><RefreshCw /> Image</Button>
          {ai && (
            <Button size="xs" variant="outline" disabled={busy || !sh.keyframe} onClick={() => run("clips", { shot_ids: [sh.id] })}><RefreshCw /> Clip</Button>
          )}
          <Button size="xs" variant="outline" disabled={busy || sh.dialogue.length === 0} onClick={() => run("voices", { shot_ids: [sh.id] })}><Mic /> Voice</Button>
        </div>
      </div>
    </Card>
  );
}
