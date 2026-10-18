import { useState } from "react";
import { Project, Story } from "@/api";
import { findShot, EditFn, RunFn } from "./story";
import { ShotCard } from "./ShotCard";
import { ShotEditorSheet } from "./ShotEditorSheet";

export function Storyboard({ project, story, busy, dirty, saving, run, edit, save }:
  { project: Project; story: Story; busy: boolean; dirty: boolean; saving: boolean; run: RunFn; edit: EditFn; save: () => void }) {
  const names = Object.fromEntries(story.characters.map((c) => [c.id, c.name]));
  const [editing, setEditing] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  return (
    <div className="space-y-6">
      {story.scenes.map((sc) => (
        <section key={sc.id} className="space-y-2">
          <h3 className="text-sm font-semibold">
            {sc.location} <span className="font-normal text-muted-foreground">· {sc.time_of_day} · {sc.mood}</span>
          </h3>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
            {sc.shots.map((sh) => (
              <ShotCard key={sh.id} project={project} shot={sh} names={names} busy={busy} run={run}
                onEdit={() => { setEditing(sh.id); setOpen(true); }} />
            ))}
          </div>
        </section>
      ))}
      <ShotEditorSheet open={open} project={project} shot={editing ? findShot(story, editing) ?? null : null} names={names}
        busy={busy} dirty={dirty} saving={saving} run={run} edit={edit} save={save} onClose={() => setOpen(false)} />
    </div>
  );
}
