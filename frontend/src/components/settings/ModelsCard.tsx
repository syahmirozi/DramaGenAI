// Settings → Models on this PC: what's installed, what this mode needs, and the switches that decide it
// (extra video models, voices, music, Foley). Missing models install in the background (provision.py).
import { useCallback, useEffect, useState } from "react";
import { CircleCheck, Download, HardDriveDownload, LoaderCircle, TriangleAlert } from "lucide-react";
import { api, LocalEngines, ModelGroup, onPc, Settings, SetupStatus } from "@/api";
import { errText, Field } from "@/components/series/shared";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Switch } from "@/components/ui/switch";

const VIDEO_SETS = ["wan14b", "ltx23", "vace"];
const gb = (b: number) => (b / 1e9).toFixed(b > 1e10 ? 0 : 1);

/** Live install progress (startup screen + Settings). */
export function SetupProgress({ st }: { st: SetupStatus }) {
  const items = st.items.filter((x) => x.state !== "skipped");
  if (!items.length) return null;
  return (
    <div className="grid gap-2">
      {items.map((x) => (
        <div key={x.id} className="grid gap-1">
          <div className="flex items-center gap-2 text-xs">
            {x.state === "done" ? <CircleCheck className="size-3.5 text-success" />
              : x.state === "failed" ? <TriangleAlert className="size-3.5 text-destructive" />
              : x.state === "running" ? <LoaderCircle className="size-3.5 animate-spin" />
              : <Download className="size-3.5 text-muted-foreground" />}
            <span className="min-w-0 flex-1 truncate font-mono">{x.label}</span>
            {x.total_bytes > 1e6 && <span className="text-muted-foreground">{gb(x.done_bytes)}/{gb(x.total_bytes)} GB</span>}
          </div>
          {x.state === "running" && x.total_bytes > 0 && <Progress value={(100 * x.done_bytes) / x.total_bytes} className="h-1" />}
          {x.error && <p className={x.state === "failed" ? "text-xs text-destructive" : "text-xs text-muted-foreground"}>{x.error}</p>}
        </div>
      ))}
    </div>
  );
}

export function ModelsCard({ s, onSaved }: { s: Settings; onSaved: (s: Settings) => void }) {
  const [groups, setGroups] = useState<ModelGroup[]>([]);
  const [st, setSt] = useState<SetupStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const refresh = useCallback(() => api.setup().then((r) => { setGroups(r.groups); setSt(r.status); }).catch((e) => setErr(errText(e))), []);
  useEffect(() => { refresh(); }, [refresh, s]);
  useEffect(() => {  // follow a running install
    if (st?.state !== "installing") return;
    const t = setInterval(refresh, 2000);
    return () => clearInterval(t);
  }, [st?.state, refresh]);

  const local = s.local;
  const save = async (patch: Partial<LocalEngines>) => {
    setErr(null);
    try { onSaved(await api.settings_put({ local: { ...local, ...patch } })); } catch (e) { setErr(errText(e)); }
  };
  const install = async (keys?: string[]) => {
    setErr(null);
    try { setSt(await api.install(keys)); setTimeout(refresh, 500); } catch (e) { setErr(errText(e)); }
  };
  const onDisk = groups.filter((g) => VIDEO_SETS.includes(g.key) && g.installed).map((g) => g.key);
  const sets = local.video_sets ?? onDisk;
  const toggleSet = (k: string, on: boolean) => save({ video_sets: on ? [...new Set([...sets, k])] : sets.filter((x) => x !== k) });
  const missingNeeded = groups.filter((g) => g.needed && !g.installed);
  const busy = st?.state === "installing";
  if (!onPc(s.mode)) return null;  // server modes install nothing on this PC

  return (
    <Card className="gap-4 py-4">
      <CardHeader className="px-4">
        <CardTitle className="flex items-center gap-2 text-base"><HardDriveDownload className="size-4" /> Models on this PC</CardTitle>
        <CardDescription>
          Everything this mode needs is checked at every start and installed when missing. Switch extras on here; they
          download in the background.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4 px-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Voices" htmlFor="m-voice" hint={local.voice_engine === "qwen3"
            ? "A designed voice per character, cloned for every line. Kokoro stays the fallback."
            : "Kokoro's 12 fixed voices: fast, no GPU."}>
            <Select value={local.voice_engine} onValueChange={(v) => save({ voice_engine: v as LocalEngines["voice_engine"] })}>
              <SelectTrigger id="m-voice" className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="qwen3">Qwen3-TTS (designed + cloned)</SelectItem>
                <SelectItem value="kokoro">Kokoro (fixed voices)</SelectItem>
              </SelectContent>
            </Select>
          </Field>
          <div className="grid content-start gap-3 pt-1">
            <div className="flex items-center justify-between gap-3">
              <Label htmlFor="m-music" className="font-normal">Background score (ACE-Step)</Label>
              <Switch id="m-music" checked={local.music} onCheckedChange={(v) => save({ music: v })} />
            </div>
            <div className="flex items-center justify-between gap-3">
              <Label htmlFor="m-foley" className="font-normal">Sound effects from clips (Foley)</Label>
              <Switch id="m-foley" checked={local.foley} onCheckedChange={(v) => save({ foley: v })} />
            </div>
          </div>
        </div>
        <Separator />
        <div className="grid gap-2">
          {groups.map((g) => (
            <div key={g.key} className="flex flex-wrap items-center gap-2 text-sm">
              <span className="min-w-0 flex-1">
                <span className="font-medium">{g.label}</span>
                <span className="block text-xs text-muted-foreground">~{g.gb} GB{g.hint ? ` · ${g.hint}` : ""}</span>
              </span>
              {g.installed ? <Badge variant="secondary">installed</Badge>
                : g.needed ? <Badge variant="outline" className="text-warning">needed</Badge>
                : <Badge variant="outline">not installed</Badge>}
              {VIDEO_SETS.includes(g.key) && (
                <Switch aria-label={`Keep ${g.label}`} checked={sets.includes(g.key)} onCheckedChange={(v) => toggleSet(g.key, v)} />
              )}
              {!g.installed && (
                <Button size="xs" variant="outline" disabled={busy} onClick={() => install([g.key])}><Download /> Install</Button>
              )}
            </div>
          ))}
        </div>
        {missingNeeded.length > 0 && !busy && (
          <Button className="w-fit" onClick={() => install()}>
            <Download /> Install what's needed ({missingNeeded.reduce((a, g) => a + g.gb, 0).toFixed(0)} GB)
          </Button>
        )}
        {st && st.state !== "idle" && (
          <>
            <p className="text-xs text-muted-foreground">{st.message}</p>
            <SetupProgress st={st} />
          </>
        )}
        {err && <Alert variant="destructive"><TriangleAlert /><AlertDescription>{err}</AlertDescription></Alert>}
      </CardContent>
    </Card>
  );
}
