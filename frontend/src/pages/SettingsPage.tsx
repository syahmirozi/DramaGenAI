import { useCallback, useEffect, useState } from "react";
import { Bot, ChevronDown, CircleCheck, Cloud, KeyRound, LoaderCircle, PlugZap, RefreshCw, TriangleAlert } from "lucide-react";
import { api, Health, Settings, SettingsUpdate } from "@/api";
import { PageHeader } from "@/components/PageHeader";
import { CloudVideoCard } from "@/components/settings/CloudVideoCard";
import { ConfirmButton, errText, Field } from "@/components/series/shared";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

type Msg = { ok: boolean; text: string };

export default function SettingsPage({ onChanged }: { onChanged: () => void }) {
  const [s, setS] = useState<Settings | null>(null);
  const [key, setKey] = useState("");
  const [models, setModels] = useState<string[]>([]);
  const [model, setModel] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [msg, setMsg] = useState<Msg | null>(null);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [health, setHealth] = useState<Health | null>(null);

  const refreshHealth = useCallback(() => {
    setHealth(null);
    api.health().then(setHealth).catch(() => setHealth({ ollama: false, comfyui: false }));
  }, []);
  useEffect(() => {
    api.settings_get().then(setS).catch((e) => setLoadErr(errText(e)));
    refreshHealth();
  }, [refreshHealth]);
  useEffect(() => { if (s) { setModel(s.openai_model); setBaseUrl(s.openai_base_url); } }, [s]);

  const act = async (fn: () => Promise<void>) => {
    setBusy(true); setMsg(null);
    try { await fn(); } catch (e) { setMsg({ ok: false, text: errText(e) }); } finally { setBusy(false); }
  };
  const test = () => act(async () => {
    const r = await api.testOpenAI();
    setModels(r.models);
    setMsg({ ok: true, text: `Key works: ${r.models.length} chat models available${r.model_available ? "" : " (pick one below)"}.` });
  });
  const saveKey = () => act(async () => {
    setS(await api.settings_put({ openai_api_key: key }));
    setKey("");
    const r = await api.testOpenAI();
    setModels(r.models);
    setMsg({ ok: true, text: `Key works: ${r.models.length} chat models available${r.model_available ? "" : " (pick one below)"}.` });
  });
  const update = (data: SettingsUpdate) => act(async () => {
    setS(await api.settings_put(data));
    onChanged();
  });

  if (!s) {
    return (
      <div className="space-y-4">
        <PageHeader title="Settings" />
        {loadErr ? <Alert variant="destructive"><TriangleAlert /><AlertDescription>{loadErr}</AlertDescription></Alert>
          : <><Skeleton className="h-40 w-full rounded-xl" /><Skeleton className="h-56 w-full rounded-xl" /></>}
      </div>
    );
  }

  const modelOptions = models.includes(s.openai_model) ? models : [s.openai_model, ...models];
  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <PageHeader title="Settings" description="Script writer, OpenAI account, cloud video and service status" />

      <Card className="gap-4 py-4">
        <CardHeader className="px-4">
          <CardTitle className="text-base">Script writer</CardTitle>
          <CardDescription>Which model writes stories, characters and shot lists. Images and voices always run locally.</CardDescription>
        </CardHeader>
        <CardContent className="px-4">
          <RadioGroup value={s.script_provider} disabled={busy} className="grid gap-2 sm:grid-cols-2"
            onValueChange={(v) => v !== s.script_provider && update({ script_provider: v as Settings["script_provider"] })}>
            <ProviderOption value="ollama" icon={Bot} title="Local (Ollama)" sub="qwen2.5 14B · free · private" />
            <ProviderOption value="openai" icon={Cloud} title="ChatGPT (OpenAI)" disabled={!s.openai_key_set}
              sub={s.openai_key_set ? s.openai_model : "add an API key first"} />
          </RadioGroup>
        </CardContent>
      </Card>

      <Card className="gap-4 py-4">
        <CardHeader className="px-4">
          <CardTitle className="flex items-center gap-2 text-base"><KeyRound className="size-4" /> OpenAI account</CardTitle>
          <CardDescription>
            Uses an API key from platform.openai.com → API keys (billed per use there). A ChatGPT Plus/Pro subscription does not
            include API access. The key stays on this PC and is never sent back to the browser.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 px-4">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className={cn("size-2 rounded-full", s.openai_key_set ? "bg-success" : "bg-muted-foreground/50")} />
            {s.openai_key_set
              ? <span>Key saved <span className="font-mono">{s.openai_key_hint}</span>{s.openai_key_from_env && " (from OPENAI_API_KEY env var)"}</span>
              : <span className="text-muted-foreground">No key saved</span>}
          </div>
          <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (key.trim()) saveKey(); }}>
            <Field label={s.openai_key_set ? "Replace key" : "API key"} htmlFor="st-key" className="min-w-48 flex-1">
              <Input id="st-key" type="password" autoComplete="off" placeholder="sk-…" value={key} onChange={(e) => setKey(e.target.value)} />
            </Field>
            <Button type="submit" disabled={busy || !key.trim()}>{busy ? <LoaderCircle className="animate-spin" /> : <CircleCheck />} Save &amp; test</Button>
          </form>

          {s.openai_key_set && (
            <>
              <div className="flex flex-wrap items-end gap-2">
                <Field label="Model" htmlFor="st-model" className="min-w-48 flex-1">
                  {models.length ? (
                    <Select value={s.openai_model} disabled={busy} onValueChange={(v) => update({ openai_model: v })}>
                      <SelectTrigger id="st-model" className="w-full"><SelectValue /></SelectTrigger>
                      <SelectContent>{modelOptions.map((m) => <SelectItem key={m} value={m}>{m}</SelectItem>)}</SelectContent>
                    </Select>
                  ) : (
                    <Input id="st-model" value={model} disabled={busy} onChange={(e) => setModel(e.target.value)}
                      onBlur={() => model.trim() && model !== s.openai_model && update({ openai_model: model.trim() })} />
                  )}
                </Field>
                <Button variant="outline" disabled={busy} onClick={test}><PlugZap /> Test connection</Button>
              </div>
              <Collapsible>
                <CollapsibleTrigger asChild>
                  <Button variant="ghost" size="sm" className="group px-2 text-muted-foreground">
                    Advanced <ChevronDown className="transition-transform group-data-[state=open]:rotate-180" />
                  </Button>
                </CollapsibleTrigger>
                <CollapsibleContent className="grid gap-3 pt-2">
                  <Field label="Base URL (OpenAI-compatible)" htmlFor="st-base">
                    <Input id="st-base" value={baseUrl} disabled={busy} onChange={(e) => setBaseUrl(e.target.value)}
                      onBlur={() => baseUrl !== s.openai_base_url && update({ openai_base_url: baseUrl })} />
                  </Field>
                  {!s.openai_key_from_env && (
                    <ConfirmButton variant="outline" size="sm" className="w-fit" disabled={busy} destructive confirmLabel="Remove key"
                      title="Remove the saved OpenAI key?" description="Scripts switch back to the local Ollama model."
                      onConfirm={() => update({ openai_api_key: "", script_provider: "ollama" })}>
                      Remove saved key
                    </ConfirmButton>
                  )}
                </CollapsibleContent>
              </Collapsible>
            </>
          )}

          {msg && (
            <Alert variant={msg.ok ? "default" : "destructive"} className={msg.ok ? "border-success/40 text-success" : undefined}>
              {msg.ok ? <CircleCheck /> : <TriangleAlert />}
              <AlertDescription className={msg.ok ? "text-success" : undefined}>{msg.text}</AlertDescription>
            </Alert>
          )}
        </CardContent>
      </Card>

      <CloudVideoCard s={s} onSaved={(n) => { setS(n); onChanged(); }} />

      <Card className="gap-3 py-4">
        <CardHeader className="px-4">
          <CardTitle className="text-base">Services</CardTitle>
          <CardDescription>Local engines on this PC.</CardDescription>
          <CardAction>
            <Button variant="ghost" size="icon-sm" aria-label="Refresh status" onClick={refreshHealth}><RefreshCw /></Button>
          </CardAction>
        </CardHeader>
        <CardContent className="flex flex-wrap gap-2 px-4">
          <ServiceBadge name="Ollama" ok={health?.ollama} />
          <ServiceBadge name="ComfyUI" ok={health?.comfyui} />
          {health?.script_provider && <Badge variant="outline">scripts: {health.script_provider}</Badge>}
        </CardContent>
      </Card>
    </div>
  );
}

function ProviderOption({ value, icon: Icon, title, sub, disabled }:
  { value: string; icon: typeof Bot; title: string; sub: string; disabled?: boolean }) {
  return (
    <Label htmlFor={`sp-${value}`}
      className={cn("cursor-pointer items-start gap-3 rounded-lg border p-3 font-normal transition-colors hover:bg-accent/40",
        "has-[[data-state=checked]]:border-primary has-[[data-state=checked]]:bg-primary/10", disabled && "cursor-not-allowed opacity-60")}>
      <RadioGroupItem id={`sp-${value}`} value={value} disabled={disabled} className="mt-0.5" />
      <Icon className="size-5 shrink-0 text-muted-foreground" />
      <span className="grid min-w-0 gap-1">
        <span className="font-medium">{title}</span>
        <span className="truncate text-xs text-muted-foreground">{sub}</span>
      </span>
    </Label>
  );
}

function ServiceBadge({ name, ok }: { name: string; ok?: boolean }) {
  return (
    <Badge variant="secondary" className="gap-1.5">
      <span className={cn("size-2 rounded-full", ok == null ? "animate-pulse bg-muted-foreground" : ok ? "bg-success" : "bg-destructive")} />
      {name} {ok == null ? "…" : ok ? "up" : "down"}
    </Badge>
  );
}
