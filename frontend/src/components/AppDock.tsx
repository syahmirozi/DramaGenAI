import { BarChart3, Clapperboard, Rocket, Settings } from "lucide-react";
import { Health } from "@/api";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { activeJob, useJobs } from "@/lib/jobs";
import { href } from "@/lib/router";
import { cn } from "@/lib/utils";

const ITEMS = [
  { key: "series", label: "Series", icon: Clapperboard },
  { key: "analytics", label: "Analytics", icon: BarChart3 },
  { key: "publish", label: "Publish", icon: Rocket },
  { key: "settings", label: "Settings", icon: Settings },
];

/** Floating bottom navigation dock (phone-first, also used on desktop). */
export function AppDock({ active, health }: { active: string; health: Health | null }) {
  const running = activeJob(useJobs());
  // local mode: Ollama + ComfyUI must be up; Claude mode: ComfyUI + a logged-in CLI; server mode: every server
  const servers = Object.values(health?.servers ?? {});
  const serversUp = servers.length > 0 && servers.every(Boolean);
  const ok = !health ? null : health.mode === "server" ? serversUp
    : health.mode === "claude_server" ? serversUp && !!health.claude
    : health.mode === "claude" ? !!health.claude && health.comfyui : health.ollama && health.comfyui;
  const status = !health ? "" : health.mode === "server"
    ? `Server mode · ${servers.filter(Boolean).length}/${servers.length} servers up`
    : health.mode === "claude_server"
      ? `Claude + server · Claude Code ${health.claude ? "ready" : "not logged in"} · ${servers.filter(Boolean).length}/${servers.length} servers up`
    : health.mode === "claude"
      ? `Claude + this PC · Claude Code ${health.claude ? "ready" : "not logged in"} · ComfyUI ${health.comfyui ? "up" : "down"}`
      : `This PC · Ollama ${health.ollama ? "up" : "down"} · ComfyUI ${health.comfyui ? "up" : "down"}`;
  return (
    <nav className="fixed inset-x-0 bottom-0 z-40 flex justify-center px-4 pb-[max(env(safe-area-inset-bottom),12px)]">
      <div className="flex items-center gap-1 rounded-2xl border bg-card/90 p-1.5 shadow-lg shadow-black/30 backdrop-blur">
        {ITEMS.map(({ key, label, icon: Icon }) => (
          <Tooltip key={key}>
            <TooltipTrigger asChild>
              <a href={href(key)} aria-label={label} aria-current={active === key ? "page" : undefined}
                className={cn("relative flex w-16 flex-col items-center gap-0.5 rounded-xl px-2 py-1.5 text-[11px] font-medium text-muted-foreground transition-colors hover:bg-accent hover:text-foreground sm:w-20",
                  active === key && "bg-primary/15 text-primary hover:bg-primary/20 hover:text-primary")}>
                <Icon className="size-5" />
                {label}
                {key === "series" && running && <span className="absolute top-1 right-3 size-2 animate-pulse rounded-full bg-primary" />}
                {key === "settings" && ok != null && (
                  <span className={cn("absolute top-1 right-3 size-2 rounded-full", ok ? "bg-success" : "bg-destructive")} />
                )}
              </a>
            </TooltipTrigger>
            <TooltipContent side="top">
              {key === "settings" && health
                ? status
                : key === "series" && running ? `${running.kind}: ${running.message || running.status}` : label}
            </TooltipContent>
          </Tooltip>
        ))}
      </div>
    </nav>
  );
}
