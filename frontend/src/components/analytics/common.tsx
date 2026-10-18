import { ReactNode } from "react";
import { CircleAlert, CircleCheck, CircleSlash, Inbox, Loader, PlugZap, TriangleAlert } from "lucide-react";
import type { CheckStatus, JobStatus } from "@/api";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

/** Muted placeholder used instead of an empty chart/table. */
export function EmptyState({ icon, children, className }: { icon?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <div className={cn("flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed px-4 py-8 text-center text-sm text-muted-foreground", className)}>
      {icon ?? <Inbox className="size-6 opacity-60" />}
      <div className="max-w-xs">{children}</div>
    </div>
  );
}

/** Shown when the new analytics/publish endpoints aren't served yet (old backend still running). */
export function ApiUnavailable({ error, what = "Analytics" }: { error?: Error; what?: string }) {
  return (
    <Alert>
      <PlugZap />
      <AlertTitle>{what} API unavailable</AlertTitle>
      <AlertDescription>
        Restart DramaGen-API after updating the backend.{error?.message ? ` (${error.message})` : ""}
      </AlertDescription>
    </Alert>
  );
}

const JOB_STYLE: Record<string, { cls: string; icon: typeof CircleCheck; label: string }> = {
  done: { cls: "bg-success/15 text-success", icon: CircleCheck, label: "ok" },
  error: { cls: "bg-destructive/15 text-destructive", icon: CircleAlert, label: "error" },
  cancelled: { cls: "bg-muted text-muted-foreground", icon: CircleSlash, label: "cancelled" },
  running: { cls: "bg-primary/15 text-primary", icon: Loader, label: "running" },
  queued: { cls: "bg-muted text-muted-foreground", icon: Loader, label: "queued" },
};

export function JobStatusBadge({ status }: { status?: JobStatus }) {
  const s = JOB_STYLE[status ?? "done"] ?? JOB_STYLE.done;
  const Icon = s.icon;
  return <Badge variant="outline" className={cn("border-transparent", s.cls)}><Icon />{s.label}</Badge>;
}

const CHECK_STYLE: Record<CheckStatus, { cls: string; icon: typeof CircleCheck }> = {
  ok: { cls: "bg-success/15 text-success", icon: CircleCheck },
  warn: { cls: "bg-warning/15 text-warning", icon: TriangleAlert },
  fail: { cls: "bg-destructive/15 text-destructive", icon: CircleAlert },
};

export function CheckIcon({ status, className }: { status: CheckStatus; className?: string }) {
  const { icon: Icon } = CHECK_STYLE[status];
  const color = status === "ok" ? "text-success" : status === "warn" ? "text-warning" : "text-destructive";
  return <Icon className={cn("size-4 shrink-0", color, className)} />;
}

export function CheckStatusBadge({ status, children }: { status: CheckStatus; children: ReactNode }) {
  const s = CHECK_STYLE[status];
  const Icon = s.icon;
  return <Badge variant="outline" className={cn("border-transparent", s.cls)}><Icon />{children}</Badge>;
}

/** Small labelled number (stat tile). */
export function Stat({ label, value, hint, className }: { label: string; value: ReactNode; hint?: ReactNode; className?: string }) {
  return (
    <div className={cn("min-w-0 rounded-xl border bg-card p-3 sm:p-4", className)}>
      <div className="truncate text-xs text-muted-foreground">{label}</div>
      <div className="mt-1 truncate text-xl font-semibold sm:text-2xl">{value}</div>
      {hint && <div className="mt-0.5 truncate text-xs text-muted-foreground">{hint}</div>}
    </div>
  );
}
