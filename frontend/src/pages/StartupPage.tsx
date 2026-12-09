// First screen of the desktop app: run every model on this PC (Ollama + ComfyUI + Kokoro), use Claude Code
// for the writing with ComfyUI + Kokoro on this PC, or run on your inference servers (vLLM). Server and
// Claude mode can be set up right here.
import { useEffect, useState } from "react";
import { Cpu, LoaderCircle, Play, Server, Sparkles, TriangleAlert } from "lucide-react";
import { api, claudeText, Mode, onServer, RuntimeStatus, Settings } from "@/api";
import { errText } from "@/components/series/shared";
import { ClaudeCard } from "@/components/settings/ClaudeCard";
import { DataFolderField } from "@/components/settings/DataFolderField";
import { InferenceServersCard } from "@/components/settings/InferenceServersCard";
import { SetupProgress } from "@/components/settings/ModelsCard";
import { RolesCard } from "@/components/settings/RolesCard";
import { ServerNeedsDialog } from "@/components/settings/ServerNeedsDialog";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

export default function StartupPage({ initial, onStarted }: { initial: RuntimeStatus; onStarted: (r: RuntimeStatus) => void }) {
  const [s, setS] = useState<Settings | null>(null);
  const [mode, setMode] = useState<Mode>(initial.mode);
  const [ask, setAsk] = useState(initial.ask_on_start);
  const [rt, setRt] = useState<RuntimeStatus>(initial);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => { api.settings_get().then(setS).catch((e) => setErr(errText(e))); }, []);
  const saved = (n: Settings) => { setS(n); api.runtime().then(setRt).catch(() => {}); };

  const [installing, setInstalling] = useState(false);
  const start = async () => {
    setBusy(true); setErr(null);
    try {
      const r = await api.runtimeStart(mode, ask);
      setRt(r);
      if (r.setup?.state === "installing") setInstalling(true);  // missing models: wait here, show progress
      else if (r.issues.length) setErr(r.issues.join(" · ")); else onStarted(r);
    } catch (e) { setErr(errText(e)); } finally { setBusy(false); }
  };
  useEffect(() => {  // follow the startup installs, then go on
    if (!installing) return;
    const t = setInterval(async () => {
      try {
        const r = await api.runtime();
        setRt(r);
        if (r.setup?.state !== "installing") {
          setInstalling(false);
          if (r.setup?.state === "failed") setErr(r.setup.message);
          else if (r.issues.length) setErr(r.issues.join(" · "));
          else onStarted(r);
        }
      } catch { /* the backend restarts engines now and then: keep polling */ }
    }, 2000);
    return () => clearInterval(t);
  }, [installing, onStarted]);
  const blocking = mode !== "local" && rt.mode === mode ? rt.issues : [];
  const startLabel = { local: "Starting Ollama and ComfyUI…", claude: "Starting ComfyUI, checking Claude Code…",
    server: "Checking servers…", claude_server: "Checking Claude Code and the servers…" }[mode];
  const target = { local: "this PC", claude: "Claude + this PC", server: "the server", claude_server: "Claude + server" }[mode];

  return (
    <div className="mx-auto grid max-w-2xl gap-4 px-4 py-8">
      <div>
        <h1 className="text-2xl font-semibold">DramaGenAI</h1>
        <p className="text-sm text-muted-foreground">Where should every model run this session: scripts, characters, keyframes, voices and video?</p>
      </div>

      <Card className="gap-3 py-4"><CardContent className="px-4"><DataFolderField /></CardContent></Card>

      <RadioGroup value={mode} onValueChange={(v) => setMode(v as Mode)} className="grid gap-3 sm:grid-cols-2" disabled={busy}>
        <Choice value="local" icon={Cpu} title="This PC"
          sub="Ollama, ComfyUI and Kokoro on the RTX 3060. The app starts them now and stops them when it closes." />
        <Choice value="claude" icon={Sparkles} title="Claude + this PC"
          sub="Claude Code writes scripts and checks keyframes; ComfyUI and Kokoro make images, video and voices here. No Ollama." />
        <Choice value="server" icon={Server} title="Inference server"
          sub="Every model on your vLLM servers (DGX Spark). Nothing heavy runs on this PC." />
        <Choice value="claude_server" icon={Sparkles} title="Claude + server"
          sub="Claude Code writes scripts and checks keyframes; images, voices and video run on your vLLM servers. Nothing heavy on this PC." />
      </RadioGroup>

      {claudeText(mode) && (s ? (
        <Card className="gap-4 py-4">
          <CardHeader className="px-4">
            <CardTitle className="text-base">Claude Code</CardTitle>
            <CardDescription>Uses the Claude login on this PC (run <code>claude</code> once and sign in). Video models: Wan 2.2 and LTX-2.3 on this PC.</CardDescription>
          </CardHeader>
          <CardContent className="px-4"><ClaudeCard s={s} onSaved={saved} /></CardContent>
        </Card>
      ) : <Skeleton className="h-48 w-full rounded-xl" />)}

      {onServer(mode) && (s ? (
        <>
          <InferenceServersCard s={s} health={{ ollama: false, comfyui: false, servers: rt.servers }} onSaved={saved} />
          <Card className="gap-4 py-4">
            <CardHeader className="px-4">
              <CardTitle className="text-base">Server models</CardTitle>
              <CardDescription>One model per job. Video models are the switches on each server above.</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-3 px-4">
              <RolesCard s={s} onSaved={saved} compact mode={mode} />
              <ServerNeedsDialog autoOpen refreshKey={s} />
            </CardContent>
          </Card>
        </>
      ) : <Skeleton className="h-48 w-full rounded-xl" />)}

      <div className="flex items-center gap-2">
        <Checkbox id="ask" checked={ask} onCheckedChange={(v) => setAsk(v === true)} />
        <Label htmlFor="ask" className="font-normal">Ask me every time the app starts</Label>
      </div>

      {(err || blocking.length > 0) && (
        <Alert variant="destructive"><TriangleAlert /><AlertDescription>{err ?? blocking.join(" · ")}</AlertDescription></Alert>
      )}

      {installing && rt.setup && (
        <Card className="gap-3 py-4">
          <CardHeader className="px-4">
            <CardTitle className="text-base">Installing what this mode needs</CardTitle>
            <CardDescription>{rt.setup.message || "Checking models…"} Large models can take a while on a slow connection.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3 px-4">
            <SetupProgress st={rt.setup} />
            <Button variant="outline" className="w-fit" onClick={() => { setInstalling(false); onStarted(rt); }}>
              Continue while it installs
            </Button>
          </CardContent>
        </Card>
      )}

      <Button size="lg" onClick={start} disabled={busy || installing}>
        {busy ? <LoaderCircle className="animate-spin" /> : <Play />}
        {busy ? startLabel : `Start on ${target}`}
      </Button>
      {err && rt.started && (
        <Button variant="ghost" onClick={() => onStarted(rt)}>Continue anyway</Button>
      )}
    </div>
  );
}

function Choice({ value, icon: Icon, title, sub }: { value: Mode; icon: typeof Cpu; title: string; sub: string }) {
  return (
    <Label htmlFor={`m-${value}`}
      className={cn("cursor-pointer items-start gap-3 rounded-xl border p-4 font-normal transition-colors hover:bg-accent/40",
        "has-[[data-state=checked]]:border-primary has-[[data-state=checked]]:bg-primary/10")}>
      <RadioGroupItem id={`m-${value}`} value={value} className="mt-1" />
      <Icon className="size-6 shrink-0 text-muted-foreground" />
      <span className="grid gap-1">
        <span className="text-base font-medium">{title}</span>
        <span className="text-xs text-muted-foreground">{sub}</span>
      </span>
    </Label>
  );
}
