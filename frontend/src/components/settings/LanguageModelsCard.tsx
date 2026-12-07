// Settings card: where the language models run. Script writer: this PC (Ollama), OpenAI or an inference server;
// keyframe check: this PC (Ollama) or a vision model on a server. Local Ollama only runs while one of them uses it.
import { useCallback, useEffect, useState } from "react";
import { Bot, Cloud, Cpu, LoaderCircle, Server, TriangleAlert } from "lucide-react";
import { api, OllamaStatus, Settings, SettingsUpdate } from "@/api";
import { errText, Field } from "@/components/series/shared";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { cn } from "@/lib/utils";

const VISION_RE = /(vl|vision|omni|llava|pixtral|gemma-?3|internvl|minicpm-?v)/i;
const srvValue = (id?: string | null) => `server:${id ?? ""}`;

export function LanguageModelsCard({ s, onSaved }: { s: Settings; onSaved: (s: Settings) => void }) {
  const servers = s.servers ?? []; // absent until the API is restarted
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [ollama, setOllama] = useState<OllamaStatus | null>(null);

  const refreshOllama = useCallback(() => { api.ollamaStatus().then(setOllama).catch(() => setOllama(null)); }, []);
  useEffect(refreshOllama, [refreshOllama]);

  const act = async (fn: () => Promise<void>) => {
    setBusy(true); setErr(null);
    try { await fn(); } catch (e) { setErr(errText(e)); } finally { setBusy(false); refreshOllama(); }
  };
  const update = (data: SettingsUpdate) => act(async () => onSaved(await api.settings_put(data)));
  const applyOllama = () => act(async () => setOllama(await api.ollamaApply()));

  const pickScript = (v: string) => {
    if (v === "ollama" || v === "openai") return update({ script_provider: v });
    const srv = servers.find((x) => srvValue(x.id) === v);
    if (!srv) return;
    const keep = s.script_server === srv.id && s.script_model && srv.chat_models.includes(s.script_model);
    update({ script_provider: "server", script_server: srv.id, script_model: keep ? s.script_model : srv.chat_models[0] });
  };
  const pickQC = (v: string) => {
    if (v === "ollama") return update({ qc_provider: "ollama" });
    const srv = servers.find((x) => srvValue(x.id) === v);
    if (!srv) return;
    const keep = s.qc_server === srv.id && s.qc_model && srv.chat_models.includes(s.qc_model);
    update({ qc_provider: "server", qc_server: srv.id,
      qc_model: keep ? s.qc_model : srv.chat_models.find((m) => VISION_RE.test(m)) ?? srv.chat_models[0] });
  };

  const scriptValue = s.script_provider === "server" ? srvValue(s.script_server) : s.script_provider;
  const qcValue = s.qc_provider === "server" ? srvValue(s.qc_server) : "ollama";
  const scriptSrv = s.script_provider === "server" ? servers.find((x) => x.id === s.script_server) : undefined;
  const qcSrv = s.qc_provider === "server" ? servers.find((x) => x.id === s.qc_server) : undefined;
  const serverSub = (models: string[], current?: string | null, isCurrent?: boolean) =>
    !models.length ? "no chat model found (Test it below)" : isCurrent && current ? current : `${models.length} chat model(s)`;

  return (
    <Card className="gap-4 py-4">
      <CardHeader className="px-4">
        <CardTitle className="text-base">Language models</CardTitle>
        <CardDescription>
          Where scripts, character tags and keyframe checks run: on this PC with Ollama, or on one of your inference
          servers (vLLM). Local Ollama is only kept running while something here uses it.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4 px-4">
        <div className="grid gap-2">
          <span className="text-sm font-medium">Script writer</span>
          <RadioGroup value={scriptValue} disabled={busy} className="grid gap-2 sm:grid-cols-2"
            onValueChange={(v) => v !== scriptValue && pickScript(v)}>
            <ProviderOption id="sp" value="ollama" icon={Bot} title="This PC (Ollama)" sub="qwen2.5 14B · free · private" />
            <ProviderOption id="sp" value="openai" icon={Cloud} title="ChatGPT (OpenAI)" disabled={!s.openai_key_set}
              sub={s.openai_key_set ? s.openai_model : "add an API key first"} />
            {servers.map((x) => (
              <ProviderOption key={x.id} id="sp" value={srvValue(x.id)} icon={Server} title={`${x.label} (vLLM)`}
                disabled={!x.chat_models.length} sub={serverSub(x.chat_models, s.script_model, scriptSrv?.id === x.id)} />
            ))}
          </RadioGroup>
          {scriptSrv && (
            <ModelSelect id="sp-model" label={`Model on ${scriptSrv.label}`} value={s.script_model} options={scriptSrv.chat_models}
              disabled={busy} onChange={(m) => update({ script_model: m })} />
          )}
        </div>

        <Separator />

        <div className="grid gap-2">
          <span className="text-sm font-medium">Keyframe check (vision)</span>
          <RadioGroup value={qcValue} disabled={busy} className="grid gap-2 sm:grid-cols-2"
            onValueChange={(v) => v !== qcValue && pickQC(v)}>
            <ProviderOption id="qc" value="ollama" icon={Bot} title="This PC (Ollama)" sub="qwen2.5vl 7B" />
            {servers.map((x) => (
              <ProviderOption key={x.id} id="qc" value={srvValue(x.id)} icon={Server} title={`${x.label} (vLLM)`}
                disabled={!x.chat_models.length} sub={serverSub(x.chat_models, s.qc_model, qcSrv?.id === x.id)} />
            ))}
          </RadioGroup>
          {qcSrv && (
            <ModelSelect id="qc-model" label={`Vision model on ${qcSrv.label}`} value={s.qc_model} options={qcSrv.chat_models}
              disabled={busy} onChange={(m) => update({ qc_model: m })}
              hint="Must accept images (e.g. Qwen2.5-VL / Qwen3-VL). A text-only model makes every check fall back to “QC unavailable”." />
          )}
        </div>

        <Separator />

        <OllamaLine st={ollama} busy={busy} onApply={applyOllama} />
        {err && <Alert variant="destructive"><TriangleAlert /><AlertDescription>{err}</AlertDescription></Alert>}
      </CardContent>
    </Card>
  );
}

function OllamaLine({ st, busy, onApply }: { st: OllamaStatus | null; busy: boolean; onApply: () => void }) {
  if (!st) return null;
  const running = st.state === "running";
  const mismatch = st.service && (st.needed ? !running : st.state !== "stopped" && st.state !== "stop_pending");
  return (
    <div className="grid gap-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Cpu className="size-4 text-muted-foreground" />
        <span className={cn("size-2 rounded-full", running ? "bg-success" : "bg-muted-foreground/50")} />
        <span className="min-w-0 flex-1">
          {st.needed ? "Local Ollama is in use" : "Local Ollama isn't used: kept stopped"}
          <span className="text-muted-foreground">
            {st.service ? ` · service ${st.state?.replace("_", " ") ?? "unknown"}` : " · not a Windows service here (not managed)"}
          </span>
        </span>
        {mismatch && (
          <Button variant="outline" size="sm" disabled={busy} onClick={onApply}>
            {busy && <LoaderCircle className="animate-spin" />} {st.needed ? "Start it" : "Stop it"}
          </Button>
        )}
      </div>
      {st.error && <Alert variant="destructive"><TriangleAlert /><AlertDescription>{st.error}</AlertDescription></Alert>}
    </div>
  );
}

function ModelSelect({ id, label, value, options, disabled, onChange, hint }:
  { id: string; label: string; value?: string | null; options: string[]; disabled?: boolean; onChange: (m: string) => void; hint?: string }) {
  const opts = value && !options.includes(value) ? [value, ...options] : options;
  return (
    <Field label={label} htmlFor={id} hint={hint}>
      <Select value={value ?? undefined} disabled={disabled} onValueChange={(v) => v !== value && onChange(v)}>
        <SelectTrigger id={id} className="w-full"><SelectValue placeholder="Pick a model" /></SelectTrigger>
        <SelectContent>{opts.map((m) => <SelectItem key={m} value={m}>{m}</SelectItem>)}</SelectContent>
      </Select>
    </Field>
  );
}

function ProviderOption({ id, value, icon: Icon, title, sub, disabled }:
  { id: string; value: string; icon: typeof Bot; title: string; sub: string; disabled?: boolean }) {
  const htmlId = `${id}-${value.replace(/[^a-z0-9_-]/gi, "_")}`;
  return (
    <Label htmlFor={htmlId}
      className={cn("cursor-pointer items-start gap-3 rounded-lg border p-3 font-normal transition-colors hover:bg-accent/40",
        "has-[[data-state=checked]]:border-primary has-[[data-state=checked]]:bg-primary/10", disabled && "cursor-not-allowed opacity-60")}>
      <RadioGroupItem id={htmlId} value={value} disabled={disabled} className="mt-0.5" />
      <Icon className="size-5 shrink-0 text-muted-foreground" />
      <span className="grid min-w-0 gap-1">
        <span className="font-medium">{title}</span>
        <span className="truncate text-xs text-muted-foreground">{sub}</span>
      </span>
    </Label>
  );
}
