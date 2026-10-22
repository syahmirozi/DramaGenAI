import { Scene, Story } from "@/api";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Textarea } from "@/components/ui/textarea";
import { Field } from "@/components/series/shared";
import { EditFn } from "./story";

type TextKey = "logline" | "synopsis" | "hook" | "twist" | "cliffhanger";

export function ScriptEditor({ story, edit }: { story: Story; edit: EditFn }) {
  const area = (k: TextKey, label: string, rows = 2) => (
    <Field label={label} htmlFor={`se-${k}`}>
      <Textarea id={`se-${k}`} rows={rows} value={story[k]} onChange={(e) => edit((s) => { s[k] = e.target.value; })} />
    </Field>
  );
  const name = (id: string) => story.characters.find((c) => c.id === id)?.name ?? id;
  return (
    <div className="space-y-4">
      <Card className="gap-4 p-4">
        <Field label="Title" htmlFor="se-title">
          <Input id="se-title" value={story.title} onChange={(e) => edit((s) => { s.title = e.target.value; })} />
        </Field>
        {area("logline", "Logline")}
        {area("synopsis", "Synopsis", 5)}
        <div className="grid gap-4 md:grid-cols-3">{area("hook", "Hook")}{area("twist", "Twist")}{area("cliffhanger", "Cliffhanger")}</div>
      </Card>

      <Card className="gap-3 p-4">
        <h3 className="font-semibold">Beats</h3>
        <ol className="list-decimal space-y-1 pl-5 text-sm">{story.beats.map((b, i) => <li key={i}>{b}</li>)}</ol>
      </Card>

      <Card className="gap-3 p-4">
        <h3 className="font-semibold">Shot list</h3>
        {story.scenes.map((sc, si) => (
          <div key={sc.id} className="space-y-2">
            {si > 0 && <Separator />}
            <h4 className="text-sm font-medium">{sc.location} <span className="text-muted-foreground">· {sc.time_of_day}</span></h4>
            <SceneLooks story={story} scene={sc} onPick={(cid, lookId) => edit((s) => {
              const looks = { ...(s.scenes[si].looks ?? {}) };
              if (lookId === "default") delete looks[cid]; else looks[cid] = lookId;
              s.scenes[si].looks = looks;
            })} />
            {sc.shots.map((sh) => (
              <div key={sh.id} className="space-y-1 text-sm">
                <p><span className="font-mono text-xs text-muted-foreground">{sh.id} {sh.shot_type}</span> {sh.visual}</p>
                {sh.dialogue.map((l, i) => (
                  <p key={i} className="border-l-2 border-primary/40 pl-3">
                    <span className="font-semibold">{name(l.character_id)}</span>
                    <span className="text-muted-foreground italic"> ({l.emotion})</span>: {l.text}
                  </p>
                ))}
              </div>
            ))}
          </div>
        ))}
      </Card>
    </div>
  );
}


/** Which look (outfit/age variant) each character wears in this scene; only characters with looks. */
function SceneLooks({ story, scene, onPick }: { story: Story; scene: Scene; onPick: (cid: string, lookId: string) => void }) {
  const ids = new Set(scene.shots.flatMap((sh) => sh.characters));
  const chars = story.characters.filter((c) => ids.has(c.id) && (c.looks ?? []).length > 0);
  if (!chars.length) return null;
  return (
    <div className="flex flex-wrap gap-2">
      {chars.map((c) => (
        <Select key={c.id} value={scene.looks?.[c.id] ?? "default"} onValueChange={(v) => onPick(c.id, v)}>
          <SelectTrigger size="sm" aria-label={`${c.name}'s look in this scene`}>
            <span className="text-muted-foreground">{c.name}:</span> <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="default">Default look</SelectItem>
            {(c.looks ?? []).map((lk) => <SelectItem key={lk.id} value={lk.id}>{lk.name}</SelectItem>)}
          </SelectContent>
        </Select>
      ))}
    </div>
  );
}
