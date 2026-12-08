// The data folder: everything the app saves (settings, logs, projects, voice engine). Any drive; a new
// folder applies on the next start. Switching copies settings and keeps existing projects where they are.
import { useEffect, useState } from "react";
import { HardDrive, LoaderCircle, TriangleAlert } from "lucide-react";
import { api, HomeInfo } from "@/api";
import { errText, Field } from "@/components/series/shared";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

export function DataFolderField({ onInfo }: { onInfo?: (h: HomeInfo) => void }) {
  const [h, setH] = useState<HomeInfo | null>(null);
  const [path, setPath] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api.home().then((r) => { setH(r); setPath(r.chosen ?? r.home); onInfo?.(r); }).catch((e) => setErr(errText(e)));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const apply = async () => {
    setBusy(true); setErr(null);
    try { const r = await api.setHome(path); setH(r); onInfo?.(r); } catch (e) { setErr(errText(e)); } finally { setBusy(false); }
  };
  if (!h) return err ? <p className="text-xs text-destructive">{err}</p> : null;
  return (
    <form className="grid gap-2" onSubmit={(e) => { e.preventDefault(); apply(); }}>
      <Field label={<span className="flex items-center gap-1.5"><HardDrive className="size-4" /> Data folder</span>} htmlFor="home"
        hint={h.from_env ? "Set by DRAMAGEN_HOME on this PC."
          : `Settings, logs, projects and the voice engine are saved here, e.g. D:\DramaGenAI. In use: ${h.home}. Switching copies your settings; existing projects stay where they are.`}>
        <div className="flex gap-2">
          <Input id="home" value={path} placeholder={h.default} disabled={busy || h.from_env} onChange={(e) => setPath(e.target.value)} />
          <Button type="submit" variant="outline" disabled={busy || h.from_env || !path.trim() || path === (h.chosen ?? "")}>
            {busy && <LoaderCircle className="animate-spin" />} Use
          </Button>
        </div>
      </Field>
      {h.restart_needed && <p className="text-xs text-warning">Restart the app to use {h.chosen}.</p>}
      {err && <Alert variant="destructive"><TriangleAlert /><AlertDescription>{err}</AlertDescription></Alert>}
    </form>
  );
}
