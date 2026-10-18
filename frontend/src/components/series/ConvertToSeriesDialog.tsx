import { ReactNode, useState } from "react";
import { Copy, LoaderCircle } from "lucide-react";
import { toast } from "sonner";
import { api, Project } from "@/api";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";
import { navigate } from "@/lib/router";
import { Field, NumberSlider, toastError } from "./shared";

/** Copy a standalone drama into a new series as EP 1, optionally planning more episodes. */
export function ConvertToSeriesDialog({ project, trigger }: { project: Project; trigger: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [more, setMore] = useState(7);
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    setBusy(true);
    try {
      const s = await api.convertToSeries(project.id, { plan_more: more });
      toast.success(more ? `Series created; planning ${more} more episodes…` : "Series created");
      setOpen(false);
      navigate(`series/${s.id}`);
    } catch (e) { toastError(e); } finally { setBusy(false); }
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>{trigger}</DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Turn into a series</DialogTitle>
          <DialogDescription>
            This drama is <b>copied</b> into a new series as EP 1: its title, synopsis and characters (with portraits)
            become the series bible, and all its images, clips and outputs come along. The original stays here unchanged.
          </DialogDescription>
        </DialogHeader>
        <Field label="Plan more episodes" htmlFor="plan-more" hint="The script writer continues the story from EP 1. 0 = plan later.">
          <NumberSlider id="plan-more" value={more} onChange={setMore} min={0} max={30} />
        </Field>
        <DialogFooter>
          <Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
          <Button onClick={submit} disabled={busy}>
            {busy ? <LoaderCircle className="animate-spin" /> : <Copy />} Create series
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
