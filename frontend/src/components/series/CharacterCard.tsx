import { ReactNode } from "react";
import { RefreshCw, UserRound } from "lucide-react";
import { Character, VOICES } from "@/api";
import { AspectRatio } from "@/components/ui/aspect-ratio";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { Field } from "./shared";

export type CharField = "appearance" | "wardrobe" | "personality" | "voice";

/** Character with portrait and editable look/voice (used by series bible and episodes). */
export function CharacterCard({ c, portraitUrl, busy, onChange, onPortrait, showPersonality, note }:
  { c: Character; portraitUrl?: string; busy: boolean; onChange: (k: CharField, v: string) => void; onPortrait: () => void;
    showPersonality?: boolean; note?: ReactNode }) {
  const voices = VOICES.includes(c.voice) ? VOICES : [c.voice, ...VOICES];
  return (
    <Card className="gap-4 p-4">
      <div className="flex gap-3">
        <div className="w-24 shrink-0 overflow-hidden rounded-lg border bg-muted sm:w-28">
          <AspectRatio ratio={3 / 4}>
            {portraitUrl ? <img src={portraitUrl} alt={c.name} loading="lazy" className="size-full object-cover object-top" />
              : <div className="flex size-full items-center justify-center"><UserRound className="size-8 text-muted-foreground" /></div>}
          </AspectRatio>
        </div>
        <div className="min-w-0 flex-1 space-y-1.5">
          <div className="leading-tight font-semibold">{c.name}</div>
          <div className="text-xs text-muted-foreground capitalize">{c.gender}, {c.age} · {c.role}</div>
          <div className="flex flex-wrap gap-1">
            {c.introduced_in != null ? <Badge variant="outline">Introduced in EP {c.introduced_in}</Badge>
              : <Badge variant="outline" className="text-muted-foreground">{c.id}</Badge>}
            {!c.portrait && <Badge variant="secondary" className="text-warning">No portrait</Badge>}
          </div>
          <Button size="sm" variant="outline" disabled={busy} onClick={onPortrait}><RefreshCw /> Portrait</Button>
        </div>
      </div>
      {showPersonality && (
        <Field label="Personality">
          <Textarea rows={2} value={c.personality} onChange={(e) => onChange("personality", e.target.value)} />
        </Field>
      )}
      <Field label="Appearance">
        <Textarea rows={3} value={c.appearance} onChange={(e) => onChange("appearance", e.target.value)} />
      </Field>
      <Field label="Wardrobe">
        <Textarea rows={2} value={c.wardrobe} onChange={(e) => onChange("wardrobe", e.target.value)} />
      </Field>
      <Field label="Voice">
        <Select value={c.voice} onValueChange={(v) => onChange("voice", v)}>
          <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
          <SelectContent>{voices.map((v) => <SelectItem key={v} value={v}>{v}</SelectItem>)}</SelectContent>
        </Select>
      </Field>
      {note && <p className="text-xs text-muted-foreground">{note}</p>}
    </Card>
  );
}
