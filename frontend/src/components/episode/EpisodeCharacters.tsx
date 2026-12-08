import { RefreshCcw } from "lucide-react";
import { Character, fileUrl, Project, Story } from "@/api";
import { Card, CardDescription, CardHeader, CardTitle, CardAction } from "@/components/ui/card";
import { CharacterCard } from "@/components/series/CharacterCard";
import { ConfirmButton } from "@/components/series/shared";
import { EditFn, RunFn } from "./story";

export function EpisodeCharacters({ project, story, busy, run, edit, onSync }:
  { project: Project; story: Story; busy: boolean; run: RunFn; edit: EditFn; onSync: () => void }) {
  return (
    <div className="space-y-4">
      {project.series_id && (
        <Card className="gap-3 py-4">
          <CardHeader className="px-4">
            <CardTitle className="text-base">Series characters</CardTitle>
            <CardDescription>Pull the latest looks, tags, voices and reference sheets from the series bible.</CardDescription>
            <CardAction>
              <ConfirmButton size="sm" variant="outline" disabled={busy} confirmLabel="Sync"
                title="Sync characters from the series?"
                description="This episode's character looks, wardrobes, voices and portraits are replaced with the series bible's. Shots, dialogue and generated media stay; regenerate keyframes afterwards to apply new faces."
                onConfirm={onSync}>
                <RefreshCcw /> Sync
              </ConfirmButton>
            </CardAction>
          </CardHeader>
        </Card>
      )}
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {story.characters.map((c) => (
          <CharacterCard key={c.id} c={c} urlOf={(rel) => fileUrl(project.id, rel)} busy={busy}
            onSheet={() => run("portraits", { char_ids: [c.id] })}
            onVoice={() => run("voice_design", { char_ids: [c.id] })}
            onChange={(k, v) => edit((s) => {
              const ch = s.characters.find((x) => x.id === c.id) as Character | undefined;
              if (ch) ch[k] = v;
            })}
            note={`"Sheet" here makes an episode-only look for ${c.name}. Regenerate keyframes that include them afterwards.`} />
        ))}
      </div>
    </div>
  );
}
