// Settings card: where models run (switch mode = restart the runtime), the startup question, LAN access,
// the workspace folder, where the local engines are installed and (Claude mode) the Claude Code models.
import { useState } from "react";
import { Cpu, FolderOpen, LoaderCircle, ScanSearch, Server, Sparkles, TriangleAlert } from "lucide-react";
import { api, claudeText, ComfyFound, LocalEngines, Mode, onPc, onServer, RuntimeStatus, Settings, SettingsUpdate } from "@/api";
import { ConfirmButton, errText, Field } from "@/components/series/shared";
import { ClaudeCard } from "@/components/settings/ClaudeCard";
import { DataFolderField } from "@/components/settings/DataFolderField";
import { ServerNeedsDialog } from "@/components/settings/ServerNeedsDialog";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Switch } from "@/components/ui/switch";

export const MODE_LABEL: Record<Mode, string> = { local: "This PC", claude: "Claude + this PC", server: "Your servers",
  claude_server: "Claude + server" };
const MODE_ICON = { local: Cpu, claude: Sparkles, server: Server, claude_server: Sparkles };
const SWITCH_NOTE: Record<Mode, string> = {
  local: "Ollama and ComfyUI are started on this PC (ComfyUI can take a few minutes); every job runs locally.",
  claude: "Claude Code writes scripts and checks keyframes; ComfyUI is started for images and video, Ollama is stopped.",
  server: "Ollama and ComfyUI are stopped; every job runs on your servers. Episodes using local video models need a server video model.",
  claude_server: "Claude Code writes scripts and checks keyframes; images, voices and video run on your servers. Nothing heavy runs on this PC.",
};

export function RuntimeCard({ s, rt, onSaved, onRuntime }: {
  s: Settings; rt: RuntimeStatus | null; onSaved: (s: Settings) => void; onRuntime: (r: RuntimeStatus) => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [ws, setWs] = useState(s.workspace ?? "");
  const [local, setLocal] = useState<LocalEngines>(s.local);
  const [found, setFound] = useState<ComfyFound[] | null>(null);
  const run = async (what: string, fn: () => Promise<void>) => {
    setBusy(what); setErr(null);
    try { await fn(); } catch (e) { setErr(errText(e)); } finally { setBusy(null); }
  };
  const save = (data: SettingsUpdate, what = "save") => run(what, async () => onSaved(await api.settings_put(data)));
  const others = (["local", "claude", "server", "claude_server"] as Mode[]).filter((m) => m !== s.mode);
  const Icon = MODE_ICON[s.mode];
  const wsPending = (s.workspace ?? "") !== "" && s.workspace !== s.workspace_active;

  return (
    <Card className="gap-4 py-4">
      <CardHeader className="px-4">
        <CardTitle className="text-base">Where models run</CardTitle>
        <CardDescription>
          This PC runs Ollama, ComfyUI and Kokoro (started by the app, stopped when it closes). Claude + this PC uses
          Claude Code for the writing and the keyframe check, and ComfyUI + Kokoro for the rest. Your servers run every
          model on vLLM: scripts, images, voices and video. Nothing runs on this PC in server mode.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4 px-4">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <Icon className="size-4" />
          <span className="font-medium">{MODE_LABEL[s.mode]}</span>
          {rt?.engines.filter((e) => e.state !== "stopped").map((e) => (
            <Badge key={e.name} variant="secondary">{e.name} {e.state}</Badge>
          ))}
          <span className="ml-auto flex flex-wrap gap-2">
            {others.map((other) => (
              <ConfirmButton key={other} variant="outline" size="sm" disabled={!!busy}
                title={`Switch to ${MODE_LABEL[other]}?`} confirmLabel="Switch" description={SWITCH_NOTE[other]}
                onConfirm={() => run(other, async () => { onRuntime(await api.runtimeStart(other)); onSaved(await api.settings_get()); })}>
                {busy === other && <LoaderCircle className="animate-spin" />} {MODE_LABEL[other]}
              </ConfirmButton>
            ))}
          </span>
        </div>
        {!!rt?.issues.length && (
          <Alert variant="destructive"><TriangleAlert /><AlertDescription>{rt.issues.join(" · ")}</AlertDescription></Alert>
        )}

        <div className="flex items-center justify-between gap-3">
          <Label htmlFor="rt-ask" className="font-normal">Ask where to run each time the app starts</Label>
          <Switch id="rt-ask" checked={s.ask_on_start} disabled={!!busy} onCheckedChange={(v) => save({ ask_on_start: v })} />
        </div>
        <div className="flex items-center justify-between gap-3">
          <Label htmlFor="rt-lan" className="font-normal">Open on phones on the home network (applies on restart)</Label>
          <Switch id="rt-lan" checked={s.lan_access} disabled={!!busy} onCheckedChange={(v) => save({ lan_access: v })} />
        </div>

        <Separator />
        <DataFolderField />
        <form className="grid gap-2" onSubmit={(e) => { e.preventDefault(); save({ workspace: ws }, "ws"); }}>
          <Field label={<span className="flex items-center gap-1.5"><FolderOpen className="size-4" /> Projects folder (optional)</span>}
            htmlFor="rt-ws" hint={`In use: ${s.workspace_active}. Only if series and episodes should live somewhere else than the data folder's projects folder. Applies on the next start; existing projects aren't moved.`}>
            <div className="flex gap-2">
              <Input id="rt-ws" value={ws} placeholder={s.workspace_active} onChange={(e) => setWs(e.target.value)} />
              <button type="submit" hidden />
            </div>
          </Field>
          {wsPending && <p className="text-xs text-warning">Restart the app to use {s.workspace}.</p>}
        </form>

        {onServer(s.mode) && <ServerNeedsDialog refreshKey={s} />}
        {claudeText(s.mode) && (
          <>
            <Separator />
            <span className="text-sm font-medium">Claude Code</span>
            <ClaudeCard s={s} onSaved={onSaved} />
          </>
        )}

        {onPc(s.mode) && (
          <>
            <Separator />
            <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); save({ local }, "local"); }}>
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-medium">This PC's engines</span>
                <Button type="button" size="xs" variant="outline" className="ml-auto" disabled={!!busy}
                  onClick={() => run("detect", async () => setFound(await api.detectComfy()))}>
                  {busy === "detect" ? <LoaderCircle className="animate-spin" /> : <ScanSearch />} Find ComfyUI
                </Button>
              </div>
              {found && (found.length === 0
                ? <p className="text-xs text-muted-foreground">No ComfyUI found: install it, or start ComfyUI Desktop and press Find again.</p>
                : <div className="grid gap-1.5">
                    {found.map((f) => (
                      <div key={f.url ?? f.dir} className="flex items-center gap-2 text-xs">
                        <Badge variant="secondary">{f.kind}</Badge>
                        <span className="min-w-0 flex-1 truncate font-mono">{f.url ?? f.dir}</span>
                        <Button type="button" size="xs" variant="outline" disabled={!!busy} onClick={() => {
                          const next = f.url ? { ...local, comfy_url: f.url } : { ...local, comfy_dir: f.dir!, comfy_python: f.python! };
                          setLocal(next); save({ local: next }, "local"); setFound(null);
                        }}>Use</Button>
                      </div>
                    ))}
                  </div>)}
              <Field label="Image model (sheets, keyframes, plates, cover)" htmlFor="rt-img"
                hint={local.image_model === "qwen_edit"
                  ? "Qwen-Image-Edit-2511: people's sheets and the location plate go in as Picture 1–3. Slower, closer likeness."
                  : "SDXL + IPAdapter: fast; faces and outfits come from the sheets through IPAdapter."}>
                <Select value={local.image_model} disabled={!!busy}
                  onValueChange={(v) => { const next = { ...local, image_model: v as LocalEngines["image_model"] }; setLocal(next); save({ local: next }, "local"); }}>
                  <SelectTrigger id="rt-img" className="w-full"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="sdxl">SDXL + IPAdapter</SelectItem>
                    <SelectItem value="qwen_edit">Qwen-Image-Edit-2511 (references)</SelectItem>
                  </SelectContent>
                </Select>
              </Field>
              <Field label="ollama.exe" htmlFor="rt-ol">
                <Input id="rt-ol" value={local.ollama_exe} onChange={(e) => setLocal({ ...local, ollama_exe: e.target.value })}
                  onBlur={() => save({ local }, "local")} />
              </Field>
              <Field label="ComfyUI URL" htmlFor="rt-cu"
                hint="Using ComfyUI Desktop or another install? Start it and enter its address here: the app uses it as is and puts models and nodes where it says. If it runs on port 8000, change its port (DramaGenAI uses 8000).">
                <Input id="rt-cu" value={local.comfy_url ?? ""} placeholder="http://127.0.0.1:8188"
                  onChange={(e) => setLocal({ ...local, comfy_url: e.target.value })} onBlur={() => save({ local }, "local")} />
              </Field>
              <Field label="ComfyUI folder" htmlFor="rt-cd" hint="Only needed if the app should start ComfyUI itself.">
                <Input id="rt-cd" value={local.comfy_dir} onChange={(e) => setLocal({ ...local, comfy_dir: e.target.value })}
                  onBlur={() => save({ local }, "local")} />
              </Field>
              <Field label="ComfyUI python.exe" htmlFor="rt-cp">
                <Input id="rt-cp" value={local.comfy_python} onChange={(e) => setLocal({ ...local, comfy_python: e.target.value })}
                  onBlur={() => save({ local }, "local")} />
              </Field>
            </form>
          </>
        )}
        {err && <Alert variant="destructive"><TriangleAlert /><AlertDescription>{err}</AlertDescription></Alert>}
      </CardContent>
    </Card>
  );
}
