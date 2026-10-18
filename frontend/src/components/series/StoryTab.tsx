import { useEffect, useState } from "react";
import { ListPlus, LoaderCircle, RotateCcw, Save, Sparkles } from "lucide-react";
import { toast } from "sonner";
import { api, EpisodePlan, SeriesDetail } from "@/api";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { ConfirmButton, Field, toastError } from "./shared";

interface Draft { title: string; logline: string; synopsis: string; storyline: EpisodePlan[] }
const fromSeries = (s: SeriesDetail): Draft =>
  ({ title: s.title ?? "", logline: s.logline, synopsis: s.synopsis, storyline: structuredClone(s.storyline) });

/** Edit the bible text + per-episode plan; extend or rewrite it with the LLM. */
export function StoryTab({ series, busy, onSaved }: { series: SeriesDetail; busy: boolean; onSaved: (s: SeriesDetail) => void }) {
  const [draft, setDraft] = useState<Draft>(() => fromSeries(series));
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [count, setCount] = useState(4);
  useEffect(() => { if (!dirty) setDraft(fromSeries(series)); }, [series, dirty]);

  const edit = (fn: (d: Draft) => void) => {
    const c = structuredClone(draft);
    fn(c);
    setDraft(c);
    setDirty(true);
  };
  const save = async () => {
    setSaving(true);
    try {
      onSaved(await api.updateSeries(series.id, { ...draft, title: draft.title.trim() || null }));
      setDirty(false);
      toast.success("Story saved");
      return true;
    } catch (e) { toastError(e); return false; } finally { setSaving(false); }
  };
  const runSeries = async (fn: () => Promise<unknown>) => {
    if (dirty && !(await save())) return;
    try { await fn(); } catch (e) { toastError(e); }
  };
  const created = new Set(series.episodes.map((e) => e.number));

  return (
    <div className="space-y-4">
      {dirty && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-primary/40 bg-primary/10 px-3 py-2">
          <span className="text-sm">Unsaved changes</span>
          <div className="flex gap-2">
            <Button size="sm" variant="ghost" onClick={() => setDirty(false)}><RotateCcw /> Discard</Button>
            <Button size="sm" disabled={busy || saving} onClick={save}>
              {saving ? <LoaderCircle className="animate-spin" /> : <Save />} Save
            </Button>
          </div>
        </div>
      )}

      <div className="grid min-w-0 gap-4">
        <fieldset disabled={busy} className="min-w-0">
          <Card className="gap-4 p-4">
            <Field label="Title" htmlFor="st-title">
              <Input id="st-title" value={draft.title} onChange={(e) => edit((d) => { d.title = e.target.value; })} />
            </Field>
            <Field label="Logline" htmlFor="st-logline">
              <Textarea id="st-logline" rows={2} value={draft.logline} onChange={(e) => edit((d) => { d.logline = e.target.value; })} />
            </Field>
            <Field label="Synopsis" htmlFor="st-synopsis">
              <Textarea id="st-synopsis" rows={6} value={draft.synopsis} onChange={(e) => edit((d) => { d.synopsis = e.target.value; })} />
            </Field>
          </Card>
        </fieldset>

        <div className="space-y-2">
          <h3 className="text-sm font-semibold">Storyline</h3>
          <p className="text-xs text-muted-foreground">Edits apply to episodes whose script is written afterwards.</p>
          <Card className="gap-0 px-4 py-0">
            <Accordion type="multiple">
              {draft.storyline.map((p, i) => (
                <AccordionItem key={p.number} value={String(p.number)}>
                  <AccordionTrigger className="hover:no-underline">
                    <span className="flex min-w-0 items-center gap-2">
                      <Badge variant="secondary">EP {p.number}</Badge>
                      <span className="truncate">{p.title || "Untitled"}</span>
                      {created.has(p.number) && <Badge variant="outline" className="text-success">created</Badge>}
                    </span>
                  </AccordionTrigger>
                  <AccordionContent className="px-0.5">
                    <fieldset disabled={busy} className="grid min-w-0 gap-3">
                      <Field label="Title">
                        <Input value={p.title} onChange={(e) => edit((d) => { d.storyline[i].title = e.target.value; })} />
                      </Field>
                      <Field label="Synopsis">
                        <Textarea rows={4} value={p.synopsis} onChange={(e) => edit((d) => { d.storyline[i].synopsis = e.target.value; })} />
                      </Field>
                      <Field label="Cliffhanger">
                        <Textarea rows={2} value={p.cliffhanger} onChange={(e) => edit((d) => { d.storyline[i].cliffhanger = e.target.value; })} />
                      </Field>
                    </fieldset>
                  </AccordionContent>
                </AccordionItem>
              ))}
            </Accordion>
            {draft.storyline.length === 0 && <p className="py-4 text-sm text-muted-foreground">No episodes planned yet.</p>}
          </Card>
        </div>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <Card className="gap-3 py-4">
          <CardHeader className="px-4">
            <CardTitle className="text-base">Plan more episodes</CardTitle>
            <CardDescription>The AI continues the arc from the last planned episode.</CardDescription>
          </CardHeader>
          <CardContent className="flex items-center gap-2 px-4">
            <Input type="number" inputMode="numeric" min={1} max={20} value={count} className="w-20"
              onChange={(e) => setCount(Math.min(20, Math.max(1, +e.target.value || 1)))} />
            <Button disabled={busy || saving} onClick={() => runSeries(() => api.runSeries(series.id, "extend", { count }))}>
              <ListPlus /> Plan {count} more
            </Button>
          </CardContent>
        </Card>
        <Card className="gap-3 py-4">
          <CardHeader className="px-4">
            <CardTitle className="text-base">Rewrite bible</CardTitle>
            <CardDescription>Start over from the premise: new title, synopsis, characters and storyline.</CardDescription>
          </CardHeader>
          <CardContent className="px-4">
            <ConfirmButton variant="outline" disabled={busy} destructive confirmLabel="Rewrite"
              title="Rewrite the series bible?"
              description="Title, synopsis, characters and the storyline are replaced. Episodes already created keep their scripts and media."
              onConfirm={() => { setDirty(false); api.runSeries(series.id, "outline").catch(toastError); }}>
              <Sparkles /> Rewrite bible
            </ConfirmButton>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
