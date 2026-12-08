import { useEffect, useState } from "react";
import { Info, LoaderCircle, RotateCcw, Save, Sparkles } from "lucide-react";
import { toast } from "sonner";
import { api, Character, seriesFileUrl, SeriesDetail } from "@/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { CharacterCard } from "./CharacterCard";
import { toastError } from "./shared";

/** Series bible characters: edit looks/voices/tags, (re)generate reference sheets. */
export function SeriesCharactersTab({ series, busy, onSaved }: { series: SeriesDetail; busy: boolean; onSaved: (s: SeriesDetail) => void }) {
  const [draft, setDraft] = useState<Character[]>(() => structuredClone(series.characters));
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  useEffect(() => { if (!dirty) setDraft(structuredClone(series.characters)); }, [series, dirty]);

  const save = async () => {
    setSaving(true);
    try {
      // sheets and characters added by episodes may have landed since editing began: keep the server's
      const server = new Map(series.characters.map((c) => [c.id, c]));
      const ids = new Set(draft.map((c) => c.id));
      const keepSheets = (c: Character, s: Character): Character => {
        const sl = new Map((s.looks ?? []).map((lk) => [lk.id, lk]));
        return {
          ...c, portrait: s.portrait, portrait_seed: s.portrait_seed, sheet: s.sheet, sheet_seed: s.sheet_seed,
          voice_sample: s.voice_sample, voice_text: s.voice_text,
          looks: (c.looks ?? []).map((lk) => { const x = sl.get(lk.id); return x ? { ...lk, sheet: x.sheet, sheet_seed: x.sheet_seed } : lk; }),
        };
      };
      const characters = [
        ...draft.map((c) => { const s = server.get(c.id); return s ? keepSheets(c, s) : c; }),
        ...series.characters.filter((c) => !ids.has(c.id)),
      ];
      onSaved(await api.updateSeries(series.id, { characters }));
      setDirty(false);
      toast.success("Characters saved");
      return true;
    } catch (e) { toastError(e); return false; } finally { setSaving(false); }
  };
  const portraits = async (char_ids?: string[]) => {
    if (dirty && !(await save())) return;
    try { await api.runSeries(series.id, "portraits", char_ids ? { char_ids } : {}); } catch (e) { toastError(e); }
  };
  const sheet = async (cid: string, lookId: string) => {
    if (dirty && !(await save())) return;
    try { await api.runSeries(series.id, "portraits", { looks: [[cid, lookId]] }); } catch (e) { toastError(e); }
  };
  const designVoice = async (cid: string) => {
    if (dirty && !(await save())) return;  // the new voice_style goes into the design
    try { await api.runSeries(series.id, "voices", { char_ids: [cid] }); } catch (e) { toastError(e); }
  };
  const missing = draft.filter((c) => !c.sheet?.face).map((c) => c.id);

  return (
    <div className="space-y-4">
      <Alert>
        <Info />
        <AlertDescription>
          Changes apply to episodes created afterwards, or when an episode uses "Sync characters from series".
        </AlertDescription>
      </Alert>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Button variant="outline" size="sm" disabled={busy || missing.length === 0} onClick={() => portraits(missing)}>
          <Sparkles /> Make missing sheets{missing.length ? ` (${missing.length})` : ""}
        </Button>
        {dirty && (
          <div className="flex gap-2">
            <Button size="sm" variant="ghost" onClick={() => setDirty(false)}><RotateCcw /> Discard</Button>
            <Button size="sm" disabled={busy || saving} onClick={save}>
              {saving ? <LoaderCircle className="animate-spin" /> : <Save />} Save edits
            </Button>
          </div>
        )}
      </div>
      {draft.length === 0 ? (
        <p className="text-sm text-muted-foreground">No characters yet. They are created with the series bible.</p>
      ) : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {draft.map((c, i) => (
            <CharacterCard key={c.id} c={c} urlOf={(rel) => seriesFileUrl(series.id, rel)} busy={busy} showPersonality
              onSheet={(lookId) => sheet(c.id, lookId)}
              onVoice={() => designVoice(c.id)}
              onLooks={(looks) => {
                const next = structuredClone(draft);
                next[i].looks = looks;
                setDraft(next);
                setDirty(true);
              }}
              onChange={(k, v) => {
                const next = structuredClone(draft);
                next[i][k] = v;
                if (k === "appearance") next[i].body_tags = "";   // re-derived from the new text
                if (k === "wardrobe") next[i].outfit_tags = "";
                setDraft(next);
                setDirty(true);
              }} />
          ))}
        </div>
      )}
    </div>
  );
}
