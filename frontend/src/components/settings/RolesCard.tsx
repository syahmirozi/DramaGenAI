// Server mode: which server + model does each job (scripts, keyframe check, images, voices), and which
// server voices the characters use. Video models are switched on per server (Inference servers card).
import { useState } from "react";
import { LoaderCircle, TriangleAlert } from "lucide-react";
import { api, Mode, Role, ROLES, Settings, SettingsUpdate } from "@/api";
import { errText, Field } from "@/components/series/shared";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue } from "@/components/ui/select";

const NONE = "__none__";
const key = (server: string, model: string) => `${server}\u0000${model}`;

/** mode: the mode being set up (startup screen); default the saved one. Claude + server needs no script/vision. */
export function RolesCard({ s, onSaved, compact, mode }: { s: Settings; onSaved: (s: Settings) => void; compact?: boolean; mode?: Mode }) {
  const claudeWrites = (mode ?? s.mode) === "claude_server";
  const servers = s.servers ?? [];
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const save = async (data: SettingsUpdate) => {
    setBusy(true); setErr(null);
    try { onSaved(await api.settings_put(data)); } catch (e) { setErr(errText(e)); } finally { setBusy(false); }
  };

  /** Chat roles list the chat models first; image/voice roles the other models first. */
  const options = (role: Role) => servers.map((x) => {
    const chat = role === "script" || role === "vision";
    const first = chat ? x.chat_models : x.models.filter((m) => !x.chat_models.includes(m));
    const rest = x.models.filter((m) => !first.includes(m));
    const cur = s.roles?.[role];  // keep a model the server no longer lists visible (and replaceable)
    const stale = cur?.server === x.id && !x.models.includes(cur.model) ? [cur.model] : [];
    return { srv: x, models: [...stale, ...first, ...rest] };
  }).filter((g) => g.models.length);

  const tts = s.roles?.tts ? servers.find((x) => x.id === s.roles.tts?.server) : undefined;
  const ttsVoices = tts?.voices ?? [];

  const body = (
    <div className="grid gap-3">
      {ROLES.filter((r) => !(claudeWrites && (r.key === "script" || r.key === "vision"))).map((r) => {
        const cur = s.roles?.[r.key];
        const groups = options(r.key);
        return (
          <Field key={r.key} label={r.label} htmlFor={`role-${r.key}`} hint={r.hint}>
            <Select value={cur ? key(cur.server, cur.model) : NONE} disabled={busy || !groups.length}
              onValueChange={(v) => {
                if (v === NONE) return save({ roles: { [r.key]: null } });
                const [server, model] = v.split("\u0000");
                save({ roles: { [r.key]: { server, model } } });
              }}>
              <SelectTrigger id={`role-${r.key}`} className="w-full">
                <SelectValue placeholder={groups.length ? "Pick a model" : "Add and test a server first"} />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={NONE}>Not set</SelectItem>
                {groups.map((g) => (
                  <SelectGroup key={g.srv.id}>
                    <SelectLabel>{g.srv.label}</SelectLabel>
                    {g.models.map((m) => <SelectItem key={m} value={key(g.srv.id, m)}>{m}</SelectItem>)}
                  </SelectGroup>
                ))}
              </SelectContent>
            </Select>
          </Field>
        );
      })}
      {tts && <VoiceFields s={s} voices={ttsVoices} busy={busy} save={save} />}
      {busy && <LoaderCircle className="size-4 animate-spin text-muted-foreground" />}
      {err && <Alert variant="destructive"><TriangleAlert /><AlertDescription>{err}</AlertDescription></Alert>}
    </div>
  );
  if (compact) return body;
  return (
    <Card className="gap-4 py-4">
      <CardHeader className="px-4">
        <CardTitle className="text-base">Server models</CardTitle>
        <CardDescription>
          In server mode every job runs on your servers. Pick the model for each one; video models are switched on per
          server below. Test a server to list its models and voices.
        </CardDescription>
      </CardHeader>
      <CardContent className="px-4">{body}</CardContent>
    </Card>
  );
}

/** Comma-separated voice lists per gender (empty = all of the server's voices) and the narrator. */
function VoiceFields({ s, voices, busy, save }: {
  s: Settings; voices: string[]; busy: boolean; save: (d: SettingsUpdate) => Promise<void>;
}) {
  const [female, setFemale] = useState((s.voices?.female ?? []).join(", "));
  const [male, setMale] = useState((s.voices?.male ?? []).join(", "));
  const list = (t: string) => t.split(",").map((x) => x.trim()).filter(Boolean);
  const commit = () => save({ voices: { female: list(female), male: list(male), narrator: s.voices?.narrator ?? null } });
  return (
    <div className="grid gap-3 rounded-lg border p-3 sm:grid-cols-2">
      <p className="text-xs text-muted-foreground sm:col-span-2">
        Server voices: {voices.length ? voices.join(", ") : "none listed (test the server)"}. Characters keep distinct
        voices by position in these lists; empty = all voices.
      </p>
      <Field label="Female voices" htmlFor="v-f">
        <Input id="v-f" value={female} disabled={busy} placeholder="vivian, serena" onChange={(e) => setFemale(e.target.value)} onBlur={commit} />
      </Field>
      <Field label="Male voices" htmlFor="v-m">
        <Input id="v-m" value={male} disabled={busy} placeholder="ryan, aiden" onChange={(e) => setMale(e.target.value)} onBlur={commit} />
      </Field>
      <Field label="Narrator" htmlFor="v-n" className="sm:col-span-2">
        <Select value={s.voices?.narrator ?? NONE} disabled={busy || !voices.length}
          onValueChange={(v) => save({ voices: { female: list(female), male: list(male), narrator: v === NONE ? null : v } })}>
          <SelectTrigger id="v-n" className="w-full"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value={NONE}>First server voice</SelectItem>
            {voices.map((v) => <SelectItem key={v} value={v}>{v}</SelectItem>)}
          </SelectContent>
        </Select>
      </Field>
    </div>
  );
}
