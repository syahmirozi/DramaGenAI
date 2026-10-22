import { useEffect, useState } from "react";
import { Info, LoaderCircle, MapPin, RefreshCw, RotateCcw, Save, Sparkles, Tags, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { api, Location, seriesFileUrl, SeriesDetail } from "@/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { AspectRatio } from "@/components/ui/aspect-ratio";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { ConfirmButton, Field, toastError } from "./shared";

/** Series locations: empty wide plates reused by every scene set there (matched by name). */
export function LocationsTab({ series, busy, onSaved }: { series: SeriesDetail; busy: boolean; onSaved: (s: SeriesDetail) => void }) {
  const [draft, setDraft] = useState<Location[]>(() => structuredClone(series.locations ?? []));
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  useEffect(() => { if (!dirty) setDraft(structuredClone(series.locations ?? [])); }, [series, dirty]);

  const set = (i: number, patch: Partial<Location>) => {
    setDraft((d) => d.map((l, j) => (j === i ? { ...l, ...patch } : l)));
    setDirty(true);
  };
  const save = async () => {
    setSaving(true);
    try {
      // plates may have landed while editing: keep the server's
      const server = new Map((series.locations ?? []).map((l) => [l.id, l]));
      const locations = draft.map((l) => { const s = server.get(l.id); return s ? { ...l, plate: s.plate, plate_seed: s.plate_seed } : l; });
      onSaved(await api.updateSeries(series.id, { locations }));
      setDirty(false);
      toast.success("Locations saved");
      return true;
    } catch (e) { toastError(e); return false; } finally { setSaving(false); }
  };
  const run = async (stage: "locations" | "tags", loc_ids?: string[]) => {
    if (dirty && !(await save())) return;
    try { await api.runSeries(series.id, stage, loc_ids ? { loc_ids } : {}); } catch (e) { toastError(e); }
  };
  const missing = draft.filter((l) => !l.plate).map((l) => l.id);

  return (
    <div className="space-y-4">
      <Alert>
        <Info />
        <AlertDescription>
          Locations are collected from episode scripts (same name = same place). Their tags keep every shot there looking alike;
          plates are reference images for you and for cloud video models.
        </AlertDescription>
      </Alert>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" disabled={busy || missing.length === 0} onClick={() => run("locations", missing)}>
            <Sparkles /> Make missing plates{missing.length ? ` (${missing.length})` : ""}
          </Button>
          <ConfirmButton variant="ghost" size="sm" disabled={busy || !series.characters.length} confirmLabel="Re-tag"
            title="Re-derive all tags?" description="Character, look and location tags are rewritten from the current descriptions (your manual tag edits are replaced)."
            onConfirm={() => run("tags")}>
            <Tags /> Re-tag everything
          </ConfirmButton>
        </div>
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
        <p className="text-sm text-muted-foreground">No locations yet. They appear once an episode script is written.</p>
      ) : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {draft.map((l, i) => (
            <Card key={l.id} className="gap-3 p-4">
              <div className="flex gap-3">
                <div className="w-24 shrink-0 overflow-hidden rounded-lg border bg-muted sm:w-28">
                  <AspectRatio ratio={9 / 16}>
                    {l.plate ? <a href={seriesFileUrl(series.id, l.plate)} target="_blank" rel="noreferrer">
                      <img src={seriesFileUrl(series.id, l.plate)} alt={l.name} loading="lazy" className="size-full object-cover" /></a>
                      : <div className="flex size-full items-center justify-center"><MapPin className="size-8 text-muted-foreground" /></div>}
                  </AspectRatio>
                </div>
                <div className="grid min-w-0 flex-1 content-start gap-2">
                  <Field label="Name"><Input value={l.name} onChange={(e) => set(i, { name: e.target.value })} /></Field>
                  <div className="flex gap-1">
                    <Button size="sm" variant="outline" disabled={busy} onClick={() => run("locations", [l.id])}>
                      <RefreshCw /> {l.plate ? "Plate" : "Make plate"}
                    </Button>
                    <ConfirmButton size="icon-sm" variant="ghost" aria-label={`Remove ${l.name}`} destructive confirmLabel="Remove"
                      title={`Remove "${l.name}"?`} description="Scenes set there are re-linked (and the location re-created) next time keyframes run."
                      disabled={busy} onConfirm={() => { setDraft((d) => d.filter((_, j) => j !== i)); setDirty(true); }}>
                      <Trash2 />
                    </ConfirmButton>
                  </div>
                </div>
              </div>
              <Field label="Description">
                <Textarea rows={2} value={l.description} onChange={(e) => set(i, { description: e.target.value, tags: "" })} />
              </Field>
              <Field label="Tags"><Input value={l.tags} placeholder="auto" onChange={(e) => set(i, { tags: e.target.value })} /></Field>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
