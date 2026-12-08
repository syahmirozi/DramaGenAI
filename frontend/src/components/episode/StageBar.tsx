import { LucideIcon, AudioLines, Clapperboard, CircleCheck, Film, ImageIcon, Mic, Play, ScrollText, Users } from "lucide-react";
import { Project, Stage, Story } from "@/api";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmButton } from "@/components/series/shared";
import { cn } from "@/lib/utils";
import { RunFn } from "./story";

export interface Counts { shots: number; keyframes: number; clips: number; voices: number; sfx?: number }

interface StageDef { stage: Stage; label: string; icon: LucideIcon; done: boolean; disabled: boolean; count?: string }

/** Pipeline stage buttons with done states and counts, plus "Run missing steps". */
export function StageBar({ project, story, counts, busy, run }:
  { project: Project; story: Story | null; counts: Counts; busy: boolean; run: RunFn }) {
  const n = counts.shots;
  const has = !!story;
  const all = (k: number) => n > 0 && k === n;
  const stages: StageDef[] = [
    { stage: "portraits", label: "Characters", icon: Users, done: has && story!.characters.every((c) => c.portrait), disabled: !has || busy },
    { stage: "keyframes", label: "Keyframes", icon: ImageIcon, count: `${counts.keyframes}/${n}`, done: all(counts.keyframes), disabled: !has || busy },
    { stage: "voices", label: "Voices", icon: Mic, count: `${counts.voices}/${n}`, done: all(counts.voices), disabled: !has || busy },
    ...(project.video_mode !== "kenburns"
      ? [{ stage: "clips" as Stage, label: "Clips", icon: Film, count: `${counts.clips}/${n}`, done: all(counts.clips), disabled: !has || busy },
         { stage: "sound" as Stage, label: "Sound", icon: AudioLines, count: `${counts.sfx ?? 0}/${counts.clips}`,
           done: counts.clips > 0 && (counts.sfx ?? 0) >= counts.clips && !!project.music, disabled: !has || busy || counts.clips === 0 }]
      : []),
    { stage: "assemble", label: "Assemble", icon: Clapperboard, done: !!project.output, disabled: !has || busy || counts.keyframes < n },
  ];

  const scriptInner = <StageInner num={1} label="Script" icon={ScrollText} done={has} />;
  return (
    <Card className="gap-2 p-3">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        {has ? (
          <ConfirmButton variant="outline" className={stageCls(true)} disabled={busy} destructive confirmLabel="Rewrite"
            title="Rewrite the whole script?" onConfirm={() => run("script")}
            description="The current script is replaced, and its images and audio are no longer linked to the new shots.">
            {scriptInner}
          </ConfirmButton>
        ) : (
          <Button variant="outline" className={stageCls(false)} disabled={busy} onClick={() => run("script")}>{scriptInner}</Button>
        )}
        {stages.map((s, i) => (
          <Button key={s.stage} variant="outline" className={stageCls(s.done)} disabled={s.disabled} onClick={() => run(s.stage)}>
            <StageInner num={i + 2} label={s.label} icon={s.icon} done={s.done} count={s.count} />
          </Button>
        ))}
      </div>
      <Button className="w-full" disabled={busy} onClick={() => run("all")}><Play /> Run missing steps</Button>
    </Card>
  );
}

const stageCls = (done: boolean) => cn("h-auto min-h-11 justify-start px-3 py-2", done && "border-success/40");

function StageInner({ num, label, icon: Icon, done, count }: { num: number; label: string; icon: LucideIcon; done: boolean; count?: string }) {
  return (
    <>
      {done ? <CircleCheck className="text-success" /> : <Icon className="text-muted-foreground" />}
      <span className="flex min-w-0 flex-col items-start leading-tight">
        <span className="text-[10px] text-muted-foreground">Step {num}</span>
        <span className="truncate">{label}{count && <span className="text-muted-foreground"> {count}</span>}</span>
      </span>
    </>
  );
}
