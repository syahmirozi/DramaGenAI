// Settings card: the user's own OpenAI-compatible servers (vLLM, vLLM-Omni …), e.g. DGX Sparks on the LAN.
// A test lists the models and finds the chat ones; other models can be switched on as video models.
import { useState } from "react";
import { ChevronDown, CircleCheck, LoaderCircle, PlugZap, Plus, Server, Trash2, TriangleAlert } from "lucide-react";
import { api, Health, InferenceServer, ServerUpdate, Settings, SettingsUpdate } from "@/api";
import { ConfirmButton, errText, Field } from "@/components/series/shared";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";

type Msg = { ok: boolean; text: string };

/** Current list as updates (keys and test results are kept by the backend when left out). */
const asUpdates = (list: InferenceServer[]): ServerUpdate[] => list.map(({ id, label, base_url }) => ({ id, label, base_url }));

export function InferenceServersCard({ s, health, onSaved }:
  { s: Settings; health: Health | null; onSaved: (s: Settings) => void }) {
  const servers = s.servers ?? []; // absent until the API is restarted
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<Msg | null>(null);

  const run = async (what: string, fn: () => Promise<Msg | void>): Promise<boolean> => {
    setBusy(what); setMsg(null);
    try { const m = await fn(); if (m) setMsg(m); return true; }
    catch (e) { setMsg({ ok: false, text: errText(e) }); return false; }
    finally { setBusy(null); }
  };
  const test = (srv: InferenceServer) => run(srv.id, async () => {
    const r = await api.testServer(srv.id);
    onSaved(r.settings);
    const chat = r.models.filter((m) => m.chat).length;
    return { ok: true, text: `${srv.label}: ${r.models.length} model(s), ${chat} chat, ${r.models.length - chat} other`
      + `${r.voices?.length ? `, ${r.voices.length} voices` : ""}.` };
  });
  const add = (u: ServerUpdate) => run("add", async () => {
    const saved = await api.settings_put({ servers: [...asUpdates(servers), u] });
    onSaved(saved);
    const fresh = saved.servers.find((x) => !servers.some((o) => o.id === x.id));
    if (!fresh) return;
    const r = await api.testServer(fresh.id);
    onSaved(r.settings);
    return { ok: true, text: `${fresh.label} added: ${r.models.map((m) => m.id).join(", ") || "no models"}` };
  });
  const save = (data: SettingsUpdate, what: string) => run(what, async () => { onSaved(await api.settings_put(data)); });
  const setVideo = (srv: InferenceServer, model: string, on: boolean) =>
    save({ servers: servers.map((x) => x.id !== srv.id ? { id: x.id, label: x.label, base_url: x.base_url }
      : { id: x.id, label: x.label, base_url: x.base_url,
          video_models: on ? [...x.video_models, model] : x.video_models.filter((m) => m !== model) }) }, srv.id);

  return (
    <Card className="gap-4 py-4">
      <CardHeader className="px-4">
        <CardTitle className="flex items-center gap-2 text-base"><Server className="size-4" /> Inference servers</CardTitle>
        <CardDescription>
          Your own vLLM / vLLM-Omni servers on the network. Test one to list its models and voices, pick a model per job
          under Server models, and switch on its video models: they show up in each episode's video picker. The same
          video model on several servers renders clips in parallel.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3 px-4">
        {servers.map((srv) => {
          const up = health?.servers?.[srv.id];
          const others = srv.models.filter((m) => !srv.chat_models.includes(m));
          const stale = srv.video_models.filter((m) => !srv.models.includes(m));
          return (
            <div key={srv.id} className="grid gap-2 rounded-lg border p-3">
              <div className="flex items-center gap-2">
                <span className={cn("size-2 shrink-0 rounded-full",
                  up == null ? "bg-muted-foreground/50" : up ? "bg-success" : "bg-destructive")} />
                <span className="min-w-0 flex-1">
                  <span className="font-medium">{srv.label}</span>
                  <span className="block truncate font-mono text-xs text-muted-foreground">
                    {srv.base_url}{srv.key_set && ` · key ${srv.key_hint}`}
                  </span>
                </span>
                <Button variant="outline" size="sm" disabled={!!busy} onClick={() => test(srv)}>
                  {busy === srv.id ? <LoaderCircle className="animate-spin" /> : <PlugZap />} Test
                </Button>
                <ConfirmButton variant="ghost" size="icon-sm" aria-label={`Remove ${srv.label}`} destructive confirmLabel="Remove"
                  title={`Remove ${srv.label}?`} disabled={!!busy}
                  description="Anything set to use it switches back to this PC; episodes keep the clips it made."
                  onConfirm={() => save({ servers: asUpdates(servers.filter((x) => x.id !== srv.id)) }, srv.id)}>
                  <Trash2 />
                </ConfirmButton>
              </div>
              {srv.models.length === 0 && <p className="text-xs text-muted-foreground">No models yet: press Test.</p>}
              {srv.voices?.length > 0 && <p className="truncate text-xs text-muted-foreground">Voices: {srv.voices.join(", ")}</p>}
              {srv.chat_models.map((m) => (
                <div key={m} className="flex items-center gap-2 text-sm">
                  <span className="min-w-0 flex-1 truncate font-mono text-xs">{m}</span>
                  <Badge variant="secondary">chat</Badge>
                </div>
              ))}
              {[...others, ...stale].map((m) => (
                <div key={m} className="flex items-center gap-2 text-sm">
                  <Label htmlFor={`vm-${srv.id}-${m}`} className="min-w-0 flex-1 truncate font-mono text-xs font-normal">{m}</Label>
                  {stale.includes(m) && <Badge variant="outline" className="text-warning">not listed now</Badge>}
                  <span className="text-xs text-muted-foreground">video</span>
                  <Switch id={`vm-${srv.id}-${m}`} size="sm" disabled={!!busy} checked={srv.video_models.includes(m)}
                    onCheckedChange={(on) => setVideo(srv, m, on)} />
                </div>
              ))}
            </div>
          );
        })}

        <AddServerForm busy={!!busy} adding={busy === "add"} onAdd={add} />

        {msg && (
          <Alert variant={msg.ok ? "default" : "destructive"} className={msg.ok ? "border-success/40 text-success" : undefined}>
            {msg.ok ? <CircleCheck /> : <TriangleAlert />}
            <AlertDescription className={msg.ok ? "text-success" : undefined}>{msg.text}</AlertDescription>
          </Alert>
        )}
      </CardContent>
    </Card>
  );
}

function AddServerForm({ busy, adding, onAdd }: { busy: boolean; adding: boolean; onAdd: (u: ServerUpdate) => Promise<boolean> }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ label: "", base_url: "", api_key: "" });
  const set = (k: keyof typeof f, v: string) => setF((o) => ({ ...o, [k]: v }));
  return (
    <Collapsible open={open} onOpenChange={setOpen}>
      <CollapsibleTrigger asChild>
        <Button variant="ghost" size="sm" className="group w-fit px-2 text-muted-foreground">
          <Plus /> Add a server <ChevronDown className="transition-transform group-data-[state=open]:rotate-180" />
        </Button>
      </CollapsibleTrigger>
      <CollapsibleContent>
        <form className="grid gap-3 pt-2 sm:grid-cols-2" onSubmit={async (e) => {
          e.preventDefault();
          if (await onAdd({ label: f.label.trim() || f.base_url.trim(), base_url: f.base_url, api_key: f.api_key || undefined })) {
            setF({ label: "", base_url: "", api_key: "" }); setOpen(false);
          }
        }}>
          <Field label="Name" htmlFor="srv-label"><Input id="srv-label" placeholder="DGX Spark 1" value={f.label} onChange={(e) => set("label", e.target.value)} /></Field>
          <Field label="URL" htmlFor="srv-url" hint="http:// and /v1 are added when missing">
            <Input id="srv-url" required placeholder="192.168.0.201:8000/v1" value={f.base_url} onChange={(e) => set("base_url", e.target.value)} />
          </Field>
          <Field label="API key (optional)" htmlFor="srv-key" className="sm:col-span-2" hint="Only if the server was started with --api-key.">
            <Input id="srv-key" type="password" autoComplete="off" value={f.api_key} onChange={(e) => set("api_key", e.target.value)} />
          </Field>
          <Button type="submit" className="w-fit" disabled={busy || !f.base_url.trim()}>
            {adding ? <LoaderCircle className="animate-spin" /> : <Plus />} Add &amp; test
          </Button>
        </form>
      </CollapsibleContent>
    </Collapsible>
  );
}
