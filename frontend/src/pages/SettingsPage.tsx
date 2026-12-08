import { useCallback, useEffect, useState } from "react";
import { RefreshCw, TriangleAlert } from "lucide-react";
import { api, RuntimeStatus, Settings } from "@/api";
import { PageHeader } from "@/components/PageHeader";
import { errText } from "@/components/series/shared";
import { CloudVideoCard } from "@/components/settings/CloudVideoCard";
import { InferenceServersCard } from "@/components/settings/InferenceServersCard";
import { ModelsCard } from "@/components/settings/ModelsCard";
import { RolesCard } from "@/components/settings/RolesCard";
import { RuntimeCard } from "@/components/settings/RuntimeCard";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

export default function SettingsPage({ onChanged }: { onChanged: () => void }) {
  const [s, setS] = useState<Settings | null>(null);
  const [rt, setRt] = useState<RuntimeStatus | null>(null);
  const [loadErr, setLoadErr] = useState<string | null>(null);

  const refreshRuntime = useCallback(() => { setRt(null); api.runtime().then(setRt).catch(() => setRt(null)); }, []);
  useEffect(() => {
    api.settings_get().then(setS).catch((e) => setLoadErr(errText(e)));
    refreshRuntime();
  }, [refreshRuntime]);
  const saved = (n: Settings) => { setS(n); onChanged(); api.runtime().then(setRt).catch(() => {}); };

  if (!s) {
    return (
      <div className="space-y-4">
        <PageHeader title="Settings" />
        {loadErr ? <Alert variant="destructive"><TriangleAlert /><AlertDescription>{loadErr}</AlertDescription></Alert>
          : <><Skeleton className="h-40 w-full rounded-xl" /><Skeleton className="h-56 w-full rounded-xl" /></>}
      </div>
    );
  }

  const health = { ollama: false, comfyui: false, servers: rt?.servers };
  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <PageHeader title="Settings" description="Where models run, your servers, the workspace folder and cloud video" />

      <RuntimeCard s={s} rt={rt} onSaved={saved} onRuntime={(r) => { setRt(r); onChanged(); }} />
      <ModelsCard s={s} onSaved={saved} />
      <RolesCard s={s} onSaved={saved} />
      <InferenceServersCard s={s} health={health} onSaved={saved} />
      <CloudVideoCard s={s} onSaved={saved} />

      <Card className="gap-3 py-4">
        <CardHeader className="px-4">
          <CardTitle className="text-base">Status</CardTitle>
          <CardDescription>Engines this app runs on this PC, and your inference servers.</CardDescription>
          <CardAction>
            <Button variant="ghost" size="icon-sm" aria-label="Refresh status" onClick={refreshRuntime}><RefreshCw /></Button>
          </CardAction>
        </CardHeader>
        <CardContent className="flex flex-wrap gap-2 px-4">
          {rt?.engines.map((e) => (
            <StatusBadge key={e.name} name={e.name === "comfyui" ? "ComfyUI" : "Ollama"}
              ok={e.state === "running" || e.state === "external" ? true : e.state === "failed" ? false : undefined}
              text={e.state} />
          ))}
          {(s.servers ?? []).map((x) => <StatusBadge key={x.id} name={x.label} ok={rt?.servers?.[x.id]} />)}
        </CardContent>
      </Card>
    </div>
  );
}

/** ok undefined = idle (stopped on purpose), grey. */
function StatusBadge({ name, ok, text }: { name: string; ok?: boolean; text?: string }) {
  return (
    <Badge variant="secondary" className="gap-1.5">
      <span className={cn("size-2 rounded-full", ok == null ? "bg-muted-foreground/50" : ok ? "bg-success" : "bg-destructive")} />
      {name} {text ?? (ok == null ? "…" : ok ? "up" : "down")}
    </Badge>
  );
}
