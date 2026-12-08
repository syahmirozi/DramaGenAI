// Claude mode settings: which Claude models write (scripts, series, tags) and check keyframes, the effort
// level and where the CLI is. The login is the CLI's own (`claude` → /login); the Test button checks it.
import { useState } from "react";
import { CircleCheck, CircleX, LoaderCircle, Sparkles, TriangleAlert } from "lucide-react";
import { api, ClaudeCode, ClaudeTest, Effort, Settings } from "@/api";
import { errText, Field } from "@/components/series/shared";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

const MODELS = [
  { id: "sonnet", label: "Sonnet (latest)", hint: "fast, good writer" },
  { id: "opus", label: "Opus (latest)", hint: "best writing, uses more of your plan" },
  { id: "haiku", label: "Haiku (latest)", hint: "fastest" },
  { id: "claude-fable-5-2", label: "Fable 5.2", hint: "if your plan has it" },
];
const EFFORTS: (Effort | "default")[] = ["default", "low", "medium", "high", "xhigh", "max"];

export function ClaudeCard({ s, onSaved }: { s: Settings; onSaved: (s: Settings) => void }) {
  const [c, setC] = useState<ClaudeCode>(s.claude);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [test, setTest] = useState<ClaudeTest | null>(null);
  const save = async (next: ClaudeCode) => {
    setC(next); setBusy("save"); setErr(null);
    try { onSaved(await api.settings_put({ claude: next })); } catch (e) { setErr(errText(e)); } finally { setBusy(null); }
  };
  const runTest = async () => {
    setBusy("test"); setErr(null); setTest(null);
    try { setTest(await api.testClaude()); } catch (e) { setErr(errText(e)); } finally { setBusy(null); }
  };
  const options = (cur: string) => MODELS.some((m) => m.id === cur) ? MODELS : [...MODELS, { id: cur, label: cur, hint: "custom" }];

  return (
    <div className="grid gap-3">
      <div className="grid gap-3 sm:grid-cols-2">
        {(["model", "vision_model"] as const).map((k) => (
          <Field key={k} label={k === "model" ? "Scripts, series + tags" : "Keyframe check"} htmlFor={`cl-${k}`}
            hint={options(c[k]).find((m) => m.id === c[k])?.hint}>
            <Select value={c[k]} disabled={!!busy} onValueChange={(v) => save({ ...c, [k]: v })}>
              <SelectTrigger id={`cl-${k}`} className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                {options(c[k]).map((m) => <SelectItem key={m.id} value={m.id}>{m.label}</SelectItem>)}
              </SelectContent>
            </Select>
          </Field>
        ))}
        <Field label="Effort (scripts)" htmlFor="cl-effort" hint="Higher thinks longer before writing">
          <Select value={c.effort ?? "default"} disabled={!!busy}
            onValueChange={(v) => save({ ...c, effort: v === "default" ? null : v as Effort })}>
            <SelectTrigger id="cl-effort" className="w-full"><SelectValue /></SelectTrigger>
            <SelectContent>
              {EFFORTS.map((e) => <SelectItem key={e} value={e}>{e === "default" ? "CLI default" : e}</SelectItem>)}
            </SelectContent>
          </Select>
        </Field>
        <Field label="claude.exe" htmlFor="cl-exe" hint="Empty = found on PATH">
          <Input id="cl-exe" value={c.exe ?? ""} placeholder="claude" disabled={busy === "test"}
            onChange={(e) => setC({ ...c, exe: e.target.value })} onBlur={() => save(c)} />
        </Field>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="outline" size="sm" onClick={runTest} disabled={!!busy}>
          {busy === "test" ? <LoaderCircle className="animate-spin" /> : <Sparkles />} Test Claude Code
        </Button>
        {test && <TestResult t={test} />}
      </div>
      {err && <Alert variant="destructive"><TriangleAlert /><AlertDescription>{err}</AlertDescription></Alert>}
    </div>
  );
}

function TestResult({ t }: { t: ClaudeTest }) {
  if (!t.logged_in) {
    return <span className="flex items-center gap-1 text-xs text-destructive"><CircleX className="size-4" />{t.error}</span>;
  }
  return (
    <span className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
      <span>v{t.version} · {t.method}</span>
      {Object.entries(t.models).map(([m, e]) => (
        <span key={m} className={e ? "flex items-center gap-1 text-destructive" : "flex items-center gap-1 text-success"} title={e ?? ""}>
          {e ? <CircleX className="size-4" /> : <CircleCheck className="size-4" />}{m}{e ? `: ${e}` : ""}
        </span>
      ))}
    </span>
  );
}
