// What the inference servers still need for the chosen mode. vLLM / vLLM-Omni can't load a model over HTTP
// (each model is its own `vllm serve` process), so for a missing model this shows the command to run on
// the server; when a tested server already lists a fitting model, it says to pick it under Server models.
import { useCallback, useEffect, useState } from "react";
import { CircleCheck, Copy, ListChecks, RefreshCw, TriangleAlert } from "lucide-react";
import { toast } from "sonner";
import { api, ServerNeed } from "@/api";
import { toastError } from "@/components/series/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { ScrollArea } from "@/components/ui/scroll-area";

const STATE: Record<ServerNeed["state"], { text: string; cls: string }> = {
  ok: { text: "ready", cls: "text-success" },
  pick: { text: "pick a model", cls: "text-warning" },
  stale: { text: "server stopped serving it", cls: "text-destructive" },
  missing: { text: "not on any server", cls: "text-destructive" },
};

/** Required jobs that aren't ready (the startup screen opens the dialog when there are any). */
export const blockingNeeds = (needs: ServerNeed[]) => needs.filter((n) => n.required && n.state !== "ok");

export function ServerNeedsDialog({ autoOpen, refreshKey }: { autoOpen?: boolean; refreshKey?: unknown }) {
  const [needs, setNeeds] = useState<ServerNeed[] | null>(null);
  const [open, setOpen] = useState(false);
  const load = useCallback(() => api.serverNeeds().then((n) => {
    setNeeds(n);
    if (autoOpen && blockingNeeds(n).length) setOpen(true);
  }).catch(toastError), [autoOpen]);
  useEffect(() => { load(); }, [load, refreshKey]);
  if (!needs || !needs.length) return null;
  const blocking = blockingNeeds(needs);
  const copy = (cmd: string) => navigator.clipboard.writeText(cmd).then(() => toast.success("Command copied"), toastError);

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant={blocking.length ? "default" : "outline"} size="sm" className="w-fit">
          <ListChecks /> {blocking.length ? `Servers need ${blocking.length} model${blocking.length > 1 ? "s" : ""}` : "Server models: all set"}
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>What your servers need</DialogTitle>
          <DialogDescription>
            vLLM can't download or load a model through its API: each model runs as its own <code>vllm serve</code> on
            the server. Run a command below on the DGX Spark (one port per model), add that port under the server's
            "More URLs", press Test, then pick the model under Server models.
          </DialogDescription>
        </DialogHeader>
        <ScrollArea className="max-h-[65vh] pr-3">
          <div className="grid gap-4">
            {needs.map((n) => (
              <div key={n.role} className="grid gap-2 rounded-lg border p-3">
                <div className="flex flex-wrap items-center gap-2">
                  {n.state === "ok" ? <CircleCheck className="size-4 text-success" /> : <TriangleAlert className={`size-4 ${STATE[n.state].cls}`} />}
                  <span className="font-medium capitalize">{n.label}</span>
                  {!n.required && <Badge variant="outline">optional</Badge>}
                  <span className={`ml-auto text-xs ${STATE[n.state].cls}`}>{STATE[n.state].text}</span>
                </div>
                {n.assigned && <p className="truncate font-mono text-xs text-muted-foreground">{n.assigned}</p>}
                {n.state === "pick" && (
                  <p className="text-xs">Already on a server: {n.candidates.join(", ")}. Pick it under Server models.</p>
                )}
                {n.suggestions.map((sg) => (
                  <div key={sg.model} className="grid gap-1">
                    <div className="flex items-center gap-2 text-xs">
                      <span className="font-mono">{sg.model}</span>
                      <span className="text-muted-foreground">{sg.note}</span>
                      {!sg.documented && <Badge variant="outline" className="text-warning">check the vLLM-Omni docs</Badge>}
                    </div>
                    <div className="flex items-start gap-2">
                      <pre className="min-w-0 flex-1 overflow-x-auto rounded-md bg-muted p-2 text-xs"><code>{sg.command}</code></pre>
                      <Button size="icon-sm" variant="ghost" aria-label={`Copy the command for ${sg.model}`} onClick={() => copy(sg.command)}>
                        <Copy />
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            ))}
          </div>
        </ScrollArea>
        <Button variant="outline" size="sm" className="w-fit" onClick={load}><RefreshCw /> Check again</Button>
      </DialogContent>
    </Dialog>
  );
}
