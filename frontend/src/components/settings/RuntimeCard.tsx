// Settings card: where models run (switch mode = restart the runtime), the startup question, LAN access,
// the workspace folder and where the local engines are installed.
import { useState } from "react";
import { Cpu, FolderOpen, LoaderCircle, Server, TriangleAlert } from "lucide-react";
import { api, LocalEngines, Mode, RuntimeStatus, Settings, SettingsUpdate } from "@/api";
import { ConfirmButton, errText, Field } from "@/components/series/shared";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Separator } from "@/components/ui/separator";
import { Switch } from "@/components/ui/switch";

export const MODE_LABEL: Record<Mode, string> = { local: "This PC", server: "Your servers" };

export function RuntimeCard({ s, rt, onSaved, onRuntime }: {
  s: Settings; rt: RuntimeStatus | null; onSaved: (s: Settings) => void; onRuntime: (r: RuntimeStatus) => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [ws, setWs] = useState(s.workspace ?? "");
  const [local, setLocal] = useState<LocalEngines>(s.local);
  const run = async (what: string, fn: () => Promise<void>) => {
    setBusy(what); setErr(null);
    try { await fn(); } catch (e) { setErr(errText(e)); } finally { setBusy(null); }
  };
  const save = (data: SettingsUpdate, what = "save") => run(what, async () => onSaved(await api.settings_put(data)));
  const other: Mode = s.mode === "local" ? "server" : "local";
  const wsPending = (s.workspace ?? "") !== "" && s.workspace !== s.workspace_active;

  return (
    <Card className="gap-4 py-4">
      <CardHeader className="px-4">
        <CardTitle className="text-base">Where models run</CardTitle>
        <CardDescription>
          This PC runs Ollama, ComfyUI and Kokoro (started by the app, stopped when it closes). Your servers run every
          model on vLLM: scripts, images, voices and video. Nothing runs on this PC in server mode.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4 px-4">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          {s.mode === "local" ? <Cpu className="size-4" /> : <Server className="size-4" />}
          <span className="font-medium">{MODE_LABEL[s.mode]}</span>
          {rt?.engines.filter((e) => e.state !== "stopped").map((e) => (
            <Badge key={e.name} variant="secondary">{e.name} {e.state}</Badge>
          ))}
          <ConfirmButton variant="outline" size="sm" className="ml-auto" disabled={!!busy}
            title={`Switch to ${MODE_LABEL[other]}?`} confirmLabel="Switch"
            description={other === "server"
              ? "Ollama and ComfyUI are stopped; every job runs on your servers. Episodes using local video models need a server video model."
              : "Ollama and ComfyUI are started on this PC (ComfyUI can take a few minutes); every job runs locally."}
            onConfirm={() => run("mode", async () => { onRuntime(await api.runtimeStart(other)); onSaved(await api.settings_get()); })}>
            {busy === "mode" && <LoaderCircle className="animate-spin" />} Switch to {MODE_LABEL[other]}
          </ConfirmButton>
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
        <form className="grid gap-2" onSubmit={(e) => { e.preventDefault(); save({ workspace: ws }, "ws"); }}>
          <Field label={<span className="flex items-center gap-1.5"><FolderOpen className="size-4" /> Workspace folder</span>}
            htmlFor="rt-ws" hint={`In use: ${s.workspace_active}. Series and episodes are saved here; a new folder applies on the next start (existing projects aren't moved).`}>
            <div className="flex gap-2">
              <Input id="rt-ws" value={ws} placeholder={s.workspace_active} onChange={(e) => setWs(e.target.value)} />
              <button type="submit" hidden />
            </div>
          </Field>
          {wsPending && <p className="text-xs text-warning">Restart the app to use {s.workspace}.</p>}
        </form>

        {s.mode === "local" && (
          <>
            <Separator />
            <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); save({ local }, "local"); }}>
              <span className="text-sm font-medium">This PC's engines</span>
              <Field label="ollama.exe" htmlFor="rt-ol">
                <Input id="rt-ol" value={local.ollama_exe} onChange={(e) => setLocal({ ...local, ollama_exe: e.target.value })}
                  onBlur={() => save({ local }, "local")} />
              </Field>
              <Field label="ComfyUI folder" htmlFor="rt-cd">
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
