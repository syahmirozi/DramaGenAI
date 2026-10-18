import { ExternalLink } from "lucide-react";
import { Check, CheckStatus } from "@/api";
import { CheckIcon, CheckStatusBadge } from "@/components/analytics/common";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { href } from "@/lib/router";

// checks fixed inside the publish editor itself; everything else is fixed in the episode editor
const PUBLISH_KEYS = /publish|final|render|thumb|ready|package/i;

export const worstStatus = (checks: Check[]): CheckStatus =>
  checks.some((c) => c.status === "fail") ? "fail" : checks.some((c) => c.status === "warn") ? "warn" : "ok";

function CheckRow({ c, projectId, linkFixes }: { c: Check; projectId: string; linkFixes: boolean }) {
  const fix = linkFixes && c.status !== "ok" && !PUBLISH_KEYS.test(c.key);
  return (
    <li className="flex items-start gap-2.5 py-2">
      <CheckIcon status={c.status} className="mt-0.5" />
      <div className="min-w-0 flex-1">
        <div className="text-sm">{c.label}</div>
        {c.detail && <div className="text-xs break-words text-muted-foreground">{c.detail}</div>}
      </div>
      {fix && (
        <Button asChild variant="link" size="sm" className="h-auto shrink-0 p-0 text-xs">
          <a href={href(`episode/${projectId}`)}>Fix<ExternalLink /></a>
        </Button>
      )}
    </li>
  );
}

/** Full readiness list with links to the episode editor for script/visual issues. */
export function ChecksList({ checks, projectId }: { checks: Check[]; projectId: string }) {
  if (!checks.length) return <div className="text-sm text-muted-foreground">No checks reported.</div>;
  const order: Record<CheckStatus, number> = { fail: 0, warn: 1, ok: 2 };
  const sorted = [...checks].sort((a, b) => order[a.status] - order[b.status]);
  return (
    <div className="space-y-2">
      <ul className="divide-y">{sorted.map((c) => <CheckRow key={c.key} c={c} projectId={projectId} linkFixes />)}</ul>
      {sorted.some((c) => c.status !== "ok" && !PUBLISH_KEYS.test(c.key)) && (
        <Button asChild variant="outline" size="sm"><a href={href(`episode/${projectId}`)}>Open episode editor<ExternalLink /></a></Button>
      )}
    </div>
  );
}

/** Compact ok/warn/fail counts; tap for the detail list. */
export function CheckBadges({ checks, projectId }: { checks: Check[]; projectId: string }) {
  const n = (s: CheckStatus) => checks.filter((c) => c.status === s).length;
  const counts = (["fail", "warn", "ok"] as CheckStatus[]).filter((s) => n(s));
  if (!checks.length) return null;
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button type="button" className="flex flex-wrap gap-1 rounded-full focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          aria-label="Show readiness checks">
          {counts.map((s) => <CheckStatusBadge key={s} status={s}>{n(s)} {s === "ok" ? "ok" : s === "warn" ? "warning" : "failed"}</CheckStatusBadge>)}
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-80 max-w-[calc(100vw-2rem)]" align="start">
        <div className="mb-1 text-sm font-medium">Readiness checks</div>
        <ChecksList checks={checks} projectId={projectId} />
      </PopoverContent>
    </Popover>
  );
}
