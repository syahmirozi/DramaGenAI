// Settings card: fal.ai / Replicate keys, per-job budget, cloud model list and custom models.
import { useState } from "react";
import { ChevronDown, CircleCheck, Clapperboard, LoaderCircle, Plus, Trash2, TriangleAlert } from "lucide-react";
import { api, CloudProvider, CloudVideoModel, Settings, SettingsUpdate } from "@/api";
import { ConfirmButton, errText, Field } from "@/components/series/shared";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { usd, useVideoModes } from "@/lib/videoModes";

const PROVIDERS: { key: CloudProvider; name: string; field: "fal_api_key" | "replicate_api_token"; placeholder: string; where: string }[] = [
  { key: "fal", name: "fal.ai", field: "fal_api_key", placeholder: "fal key id:secret", where: "fal.ai → Dashboard → Keys" },
  { key: "replicate", name: "Replicate", field: "replicate_api_token", placeholder: "r8_…", where: "replicate.com → Account → API tokens" },
];

export function CloudVideoCard({ s, onSaved }: { s: Settings; onSaved: (s: Settings) => void }) {
  const modes = useVideoModes().filter((m) => m.kind === "cloud");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [budget, setBudget] = useState(String(s.cloud_budget_usd));
  const customs = s.custom_video_models ?? []; // absent until the API is restarted
  const custom = new Set(customs.map((m) => m.key));

  const save = async (data: SettingsUpdate) => {
    setBusy(true); setErr(null);
    try { onSaved(await api.settings_put(data)); return true; } catch (e) { setErr(errText(e)); return false; } finally { setBusy(false); }
  };

  return (
    <Card className="gap-4 py-4">
      <CardHeader className="px-4">
        <CardTitle className="flex items-center gap-2 text-base"><Clapperboard className="size-4" /> Cloud video models</CardTitle>
        <CardDescription>
          Optional: animate keyframes with online models (Seedance, Kling, Veo, Hailuo …) instead of this PC.
          Billed per clip by the provider; the keyframe and motion prompt are sent to them. Keys stay on this PC.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4 px-4">
        {PROVIDERS.map((p) => <KeyRow key={p.key} p={p} k={s.cloud_keys?.[p.key]} busy={busy} save={save} />)}

        <Field label="Budget per clips job (USD)" htmlFor="cv-budget" className="max-w-64"
          hint="A clips job whose estimate is higher won't start.">
          <Input id="cv-budget" type="number" min={0} step={1} inputMode="decimal" value={budget} disabled={busy}
            onChange={(e) => setBudget(e.target.value)}
            onBlur={() => { const v = Number(budget); if (Number.isFinite(v) && v >= 0 && v !== s.cloud_budget_usd) save({ cloud_budget_usd: v }); }} />
        </Field>

        <div className="grid gap-2">
          {modes.map((m) => (
            <div key={m.key} className="flex items-center gap-2 rounded-lg border px-3 py-2 text-sm">
              <span className={cn("size-2 shrink-0 rounded-full", m.available ? "bg-success" : "bg-muted-foreground/50")} />
              <span className="min-w-0 flex-1">
                <span className="font-medium">{m.label}</span>
                <span className="block truncate text-xs text-muted-foreground">{m.hint}{m.audio && " · sound"}</span>
              </span>
              <Badge variant="outline">{m.provider}</Badge>
              {m.usd_per_s != null && <Badge variant="secondary">{usd(m.usd_per_s)}/s</Badge>}
              {custom.has(m.key) && (
                <ConfirmButton variant="ghost" size="icon-sm" aria-label={`Remove ${m.label}`} destructive confirmLabel="Remove"
                  title={`Remove ${m.label}?`} description="Episodes already using it keep their clips." disabled={busy}
                  onConfirm={() => save({ custom_video_models: customs.filter((c) => c.key !== m.key) })}>
                  <Trash2 />
                </ConfirmButton>
              )}
            </div>
          ))}
        </div>

        <CustomModelForm busy={busy} onAdd={(m) => save({ custom_video_models: [...customs.filter((c) => c.key !== m.key), m] })} />

        {err && <Alert variant="destructive"><TriangleAlert /><AlertDescription>{err}</AlertDescription></Alert>}
      </CardContent>
    </Card>
  );
}

function KeyRow({ p, k, busy, save }: {
  p: (typeof PROVIDERS)[number]; k?: Settings["cloud_keys"][CloudProvider]; busy: boolean;
  save: (d: SettingsUpdate) => Promise<boolean>;
}) {
  const [val, setVal] = useState("");
  return (
    <form className="grid gap-2" onSubmit={async (e) => { e.preventDefault(); if (val.trim() && await save({ [p.field]: val })) setVal(""); }}>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className={cn("size-2 rounded-full", k?.set ? "bg-success" : "bg-muted-foreground/50")} />
        <span className="font-medium">{p.name}</span>
        {k?.set
          ? <span className="text-muted-foreground">key <span className="font-mono">{k.hint}</span>{k.from_env && " (env var)"}</span>
          : <span className="text-muted-foreground">no key · {p.where}</span>}
        {k?.set && !k.from_env && (
          <ConfirmButton variant="ghost" size="sm" className="ml-auto" disabled={busy} destructive confirmLabel="Remove key"
            title={`Remove the ${p.name} key?`} description="Its cloud models become unavailable until a key is added again."
            onConfirm={() => save({ [p.field]: "" })}>
            Remove
          </ConfirmButton>
        )}
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <Input type="password" autoComplete="off" aria-label={`${p.name} key`} placeholder={k?.set ? "replace key" : p.placeholder}
          className="min-w-48 flex-1" value={val} onChange={(e) => setVal(e.target.value)} />
        <Button type="submit" variant="outline" disabled={busy || !val.trim()}>
          {busy ? <LoaderCircle className="animate-spin" /> : <CircleCheck />} Save
        </Button>
      </div>
    </form>
  );
}

const EMPTY = { key: "", label: "", provider: "fal" as CloudProvider, endpoint: "", image_field: "image_url", durations: "5, 10",
  duration_fmt: "{s}", negative_field: "", usd_per_s: "", extra: "{}" };

function CustomModelForm({ busy, onAdd }: { busy: boolean; onAdd: (m: CloudVideoModel) => Promise<boolean> }) {
  const [f, setF] = useState(EMPTY);
  const [err, setErr] = useState<string | null>(null);
  const set = (k: keyof typeof EMPTY, v: string) => setF((o) => ({ ...o, [k]: v }));

  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setErr(null);
    let extra: Record<string, unknown>;
    try { extra = JSON.parse(f.extra || "{}"); } catch { setErr("Extra inputs must be JSON, e.g. {\"resolution\": \"720p\"}"); return; }
    const durations = f.durations.split(/[\s,]+/).map(Number).filter((n) => n > 0);
    if (!durations.length) { setErr("Give at least one clip length in seconds"); return; }
    const m: CloudVideoModel = {
      key: f.key.trim().toLowerCase(), label: f.label.trim() || f.key.trim(), provider: f.provider, endpoint: f.endpoint.trim(),
      image_field: f.image_field.trim() || "image_url", durations, duration_field: "duration", duration_fmt: f.duration_fmt,
      negative_field: f.negative_field.trim() || null, seed_field: null, extra, usd_per_s: Number(f.usd_per_s) || 0,
      audio: false, hint: "custom",
    };
    if (await onAdd(m)) setF(EMPTY);
  };

  return (
    <Collapsible>
      <CollapsibleTrigger asChild>
        <Button variant="ghost" size="sm" className="group w-fit px-2 text-muted-foreground">
          <Plus /> Add a model <ChevronDown className="transition-transform group-data-[state=open]:rotate-180" />
        </Button>
      </CollapsibleTrigger>
      <CollapsibleContent>
        <form className="grid gap-3 pt-2 sm:grid-cols-2" onSubmit={submit}>
          <p className="text-xs text-muted-foreground sm:col-span-2">
            Any image-to-video endpoint on fal.ai or Replicate. Copy the model id and input names from its API page.
          </p>
          <Field label="Key (a-z, 0-9, _)" htmlFor="cm-key"><Input id="cm-key" required pattern="[a-z0-9_]{2,40}" placeholder="fal_wan25" value={f.key} onChange={(e) => set("key", e.target.value)} /></Field>
          <Field label="Name" htmlFor="cm-label"><Input id="cm-label" placeholder="Wan 2.5 (fal)" value={f.label} onChange={(e) => set("label", e.target.value)} /></Field>
          <Field label="Provider" htmlFor="cm-prov">
            <Select value={f.provider} onValueChange={(v) => set("provider", v)}>
              <SelectTrigger id="cm-prov" className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent><SelectItem value="fal">fal.ai</SelectItem><SelectItem value="replicate">Replicate</SelectItem></SelectContent>
            </Select>
          </Field>
          <Field label="Model id" htmlFor="cm-ep"><Input id="cm-ep" required placeholder="fal-ai/… or owner/name" value={f.endpoint} onChange={(e) => set("endpoint", e.target.value)} /></Field>
          <Field label="Image input name" htmlFor="cm-img"><Input id="cm-img" value={f.image_field} onChange={(e) => set("image_field", e.target.value)} /></Field>
          <Field label="Clip lengths (s)" htmlFor="cm-dur"><Input id="cm-dur" value={f.durations} onChange={(e) => set("durations", e.target.value)} /></Field>
          <Field label="Duration format" htmlFor="cm-fmt">
            <Select value={f.duration_fmt} onValueChange={(v) => set("duration_fmt", v)}>
              <SelectTrigger id="cm-fmt" className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="{s}">"5" (text)</SelectItem>
                <SelectItem value="{s}s">"5s"</SelectItem>
                <SelectItem value="int">5 (number)</SelectItem>
              </SelectContent>
            </Select>
          </Field>
          <Field label="Negative prompt input (optional)" htmlFor="cm-neg"><Input id="cm-neg" placeholder="negative_prompt" value={f.negative_field} onChange={(e) => set("negative_field", e.target.value)} /></Field>
          <Field label="Price per second (USD)" htmlFor="cm-usd"><Input id="cm-usd" type="number" min={0} step="0.001" value={f.usd_per_s} onChange={(e) => set("usd_per_s", e.target.value)} /></Field>
          <Field label="Extra inputs (JSON)" htmlFor="cm-extra" className="sm:col-span-2">
            <Textarea id="cm-extra" rows={2} className="font-mono text-xs" value={f.extra} onChange={(e) => set("extra", e.target.value)} />
          </Field>
          {err && <Alert variant="destructive" className="sm:col-span-2"><TriangleAlert /><AlertDescription>{err}</AlertDescription></Alert>}
          <Button type="submit" className="w-fit" disabled={busy}><Plus /> Add model</Button>
        </form>
      </CollapsibleContent>
    </Collapsible>
  );
}
