import { ReactNode } from "react";
import { AudioLines, ChevronDown, Plus, RefreshCw, Shirt, Trash2, UserRound } from "lucide-react";
import { Character, Look, SheetView, VOICES } from "@/api";
import { AspectRatio } from "@/components/ui/aspect-ratio";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { ConfirmButton, Field } from "./shared";

export type CharField = "appearance" | "wardrobe" | "personality" | "voice" | "body_tags" | "outfit_tags" | "voice_style";
type UrlFn = (rel?: string | null) => string | undefined;

const VIEWS: { key: SheetView; label: string }[] = [
  { key: "face", label: "Face" }, { key: "front", label: "Front" }, { key: "back", label: "Back" },
];

/** Face / front / back reference views; falls back to the single portrait for older characters. */
export function SheetStrip({ sheet, portrait, urlOf, name, small }:
  { sheet?: Partial<Record<SheetView, string>>; portrait?: string | null; urlOf: UrlFn; name: string; small?: boolean }) {
  const views = sheet?.face ? VIEWS.filter((v) => sheet[v.key]) : portrait ? [{ key: "face" as SheetView, label: "Portrait" }] : [];
  const src = (k: SheetView) => urlOf(sheet?.[k] ?? (k === "face" ? portrait : undefined));
  if (!views.length) {
    return (
      <div className={small ? "w-16" : "w-24 sm:w-28"}>
        <AspectRatio ratio={3 / 4} className="flex items-center justify-center rounded-lg border bg-muted">
          <UserRound className="size-8 text-muted-foreground" />
        </AspectRatio>
      </div>
    );
  }
  return (
    <div className="flex gap-1.5">
      {views.map((v) => (
        <a key={v.key} href={src(v.key)} target="_blank" rel="noreferrer" title={`${name} · ${v.label}`}
          className={`${small ? "w-12" : "w-20 sm:w-24"} shrink-0 overflow-hidden rounded-lg border bg-muted`}>
          <AspectRatio ratio={3 / 4}>
            <img src={src(v.key)} alt={`${name} ${v.label}`} loading="lazy"
              className={`size-full object-cover ${v.key === "face" ? "object-center" : "object-top"}`} />
          </AspectRatio>
        </a>
      ))}
    </div>
  );
}

/** Character with reference sheet, editable look/tags/voice and outfit/age variants (looks). */
export function CharacterCard({ c, urlOf, busy, onChange, onSheet, onLooks, onVoice, showPersonality, note }:
  { c: Character; urlOf: UrlFn; busy: boolean; onChange: (k: CharField, v: string) => void;
    onSheet: (lookId: string) => void; onLooks?: (looks: Look[]) => void; onVoice?: () => void;
    showPersonality?: boolean; note?: ReactNode }) {
  const voices = VOICES.includes(c.voice) ? VOICES : [c.voice, ...VOICES];
  const looks = c.looks ?? [];
  const setLook = (i: number, patch: Partial<Look>) => onLooks?.(looks.map((lk, j) => (j === i ? { ...lk, ...patch } : lk)));
  const addLook = () => {
    const n = 1 + Math.max(0, ...looks.map((lk) => Number(lk.id.replace(/\D/g, "")) || 0));
    onLooks?.([...looks, { id: `l${n}`, name: `Look ${n}`, wardrobe: c.wardrobe }]);
  };
  return (
    <Card className="gap-4 p-4">
      <div className="grid gap-3">
        <SheetStrip sheet={c.sheet} portrait={c.portrait} urlOf={urlOf} name={c.name} />
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0 space-y-1.5">
            <div className="leading-tight font-semibold">{c.name}</div>
            <div className="text-xs text-muted-foreground capitalize">{c.gender}, {c.age} · {c.role}</div>
            <div className="flex flex-wrap gap-1">
              {c.introduced_in != null ? <Badge variant="outline">Introduced in EP {c.introduced_in}</Badge>
                : <Badge variant="outline" className="text-muted-foreground">{c.id}</Badge>}
              {!c.portrait && <Badge variant="secondary" className="text-warning">No sheet</Badge>}
              {c.portrait && !c.sheet?.face && <Badge variant="secondary" className="text-warning">Portrait only</Badge>}
            </div>
          </div>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => onSheet("default")}>
            <RefreshCw /> {c.sheet?.face ? "Sheet" : "Make sheet"}
          </Button>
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
      <Field label="Body tags" hint="Short image-model tags put first in every shot. Filled automatically; edit to fix drift.">
        <Input value={c.body_tags ?? ""} placeholder="auto" onChange={(e) => onChange("body_tags", e.target.value)} />
      </Field>
      <Field label="Wardrobe">
        <Textarea rows={2} value={c.wardrobe} onChange={(e) => onChange("wardrobe", e.target.value)} />
      </Field>
      <Field label="Outfit tags">
        <Input value={c.outfit_tags ?? ""} placeholder="auto" onChange={(e) => onChange("outfit_tags", e.target.value)} />
      </Field>
      <Field label="Voice" hint="How they sound. Qwen3-TTS designs a voice from this once; every line is cloned from that sample.">
        <Textarea rows={2} value={c.voice_style ?? ""} placeholder="e.g. low, slow, husky baritone with a faint British accent"
          onChange={(e) => onChange("voice_style", e.target.value)} />
      </Field>
      <div className="flex flex-wrap items-center gap-2">
        {c.voice_sample
          ? <audio controls preload="none" src={urlOf(c.voice_sample)} className="h-8 min-w-0 flex-1" />
          : <span className="flex-1 text-xs text-muted-foreground">No designed voice yet (made with the first voices).</span>}
        {onVoice && (
          <Button size="xs" variant="outline" disabled={busy} onClick={onVoice}>
            <AudioLines /> {c.voice_sample ? "New voice" : "Design voice"}
          </Button>
        )}
      </div>
      <Field label="Fallback voice (Kokoro)" hint="Used when Qwen3-TTS is off or not installed.">
        <Select value={c.voice} onValueChange={(v) => onChange("voice", v)}>
          <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
          <SelectContent>{voices.map((v) => <SelectItem key={v} value={v}>{v}</SelectItem>)}</SelectContent>
        </Select>
      </Field>

      <Collapsible defaultOpen={looks.length > 0}>
        <CollapsibleTrigger asChild>
          <Button variant="ghost" size="sm" className="group w-fit px-2 text-muted-foreground">
            <Shirt /> Looks ({looks.length}) <ChevronDown className="transition-transform group-data-[state=open]:rotate-180" />
          </Button>
        </CollapsibleTrigger>
        <CollapsibleContent className="grid gap-3 pt-2">
          <p className="text-xs text-muted-foreground">
            Other outfits or ages (flashback, disguise, as a child). Pick one per scene in the episode script.
            {!onLooks && " Edit looks in the series bible."}
          </p>
          {looks.map((lk, i) => (
            <div key={lk.id} className="grid gap-2 rounded-lg border p-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <SheetStrip sheet={lk.sheet} urlOf={urlOf} name={`${c.name} · ${lk.name}`} small />
                <div className="flex gap-1">
                  <Button size="sm" variant="outline" disabled={busy} onClick={() => onSheet(lk.id)}>
                    <RefreshCw /> {lk.sheet?.face ? "Sheet" : "Make sheet"}
                  </Button>
                  {onLooks && (
                    <ConfirmButton size="icon-sm" variant="ghost" aria-label={`Remove ${lk.name}`} destructive confirmLabel="Remove"
                      title={`Remove the look "${lk.name}"?`} description="Scenes using it fall back to the default look." disabled={busy}
                      onConfirm={() => onLooks(looks.filter((_, j) => j !== i))}>
                      <Trash2 />
                    </ConfirmButton>
                  )}
                </div>
              </div>
              <Field label="Name"><Input value={lk.name} disabled={!onLooks} onChange={(e) => setLook(i, { name: e.target.value })} /></Field>
              <Field label="Wardrobe"><Textarea rows={2} value={lk.wardrobe} disabled={!onLooks} onChange={(e) => setLook(i, { wardrobe: e.target.value, outfit_tags: "" })} /></Field>
              <Field label="Appearance change (optional)" hint="Only if the body changes too, e.g. 'a toddler, chubby cheeks'.">
                <Input value={lk.appearance ?? ""} disabled={!onLooks}
                  onChange={(e) => setLook(i, { appearance: e.target.value || null, body_tags: "" })} />
              </Field>
            </div>
          ))}
          {onLooks && <Button size="sm" variant="outline" className="w-fit" disabled={busy} onClick={addLook}><Plus /> Add look</Button>}
        </CollapsibleContent>
      </Collapsible>
      {note && <p className="text-xs text-muted-foreground">{note}</p>}
    </Card>
  );
}
