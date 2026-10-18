import { X } from "lucide-react";
import { api, Job } from "@/api";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";

/** Progress of the active job (with cancel), or the last job's error. Renders nothing otherwise. */
export function JobBar({ jobs }: { jobs: Job[] }) {
  const active = jobs.find((j) => j.status === "running" || j.status === "queued");
  const last = jobs[0];
  if (active) {
    const pct = Math.round(active.progress * 100);
    return (
      <div className="flex items-center gap-3 rounded-lg border bg-card px-3 py-2">
        <div className="min-w-0 flex-1 space-y-1.5">
          <div className="truncate text-sm"><span className="font-medium">{active.kind}</span>
            <span className="text-muted-foreground"> · {active.message || active.status} ({pct}%)</span></div>
          <Progress value={pct} className="h-1.5" />
        </div>
        <Button variant="ghost" size="icon" aria-label="Cancel job" onClick={() => api.cancel(active.id)}><X /></Button>
      </div>
    );
  }
  if (last?.status === "error") {
    return (
      <Alert variant="destructive">
        <AlertTitle>Last job ({last.kind}) failed</AlertTitle>
        <AlertDescription className="break-words">{last.error}</AlertDescription>
      </Alert>
    );
  }
  return null;
}
