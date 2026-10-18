import { useEffect, useState } from "react";
import { Check, ImageIcon, LoaderCircle, Sparkles, Upload } from "lucide-react";
import { toast } from "sonner";
import { api, seriesFileUrl, SeriesDetail } from "@/api";
import { AspectRatio } from "@/components/ui/aspect-ratio";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { CoverImage } from "./CoverImage";
import { Field, FilePickButton, toastError } from "./shared";

/** Current cover preview, generate/upload, and history picker. */
export function CoverTab({ series, busy, onSaved }: { series: SeriesDetail; busy: boolean; onSaved: (s: SeriesDetail) => void }) {
  const [prompt, setPrompt] = useState(series.cover_prompt ?? "");
  const [touched, setTouched] = useState(false);
  const [useChars, setUseChars] = useState(true);
  const [covers, setCovers] = useState<string[] | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);

  useEffect(() => { if (!touched) setPrompt(series.cover_prompt ?? ""); }, [series.cover_prompt, touched]);
  useEffect(() => {
    api.covers(series.id).then(setCovers).catch(() => setCovers([]));
  }, [series.id, series.updated_at, series.cover]);

  const generate = () =>
    api.runSeries(series.id, "cover", { prompt: prompt.trim() || undefined, use_characters: useChars }).catch(toastError);
  const upload = async (f: File) => {
    setUploading(true);
    try { onSaved(await api.uploadCover(series.id, f)); toast.success("Cover uploaded"); } catch (e) { toastError(e); } finally { setUploading(false); }
  };
  const select = async (p: string) => {
    if (p === series.cover) return;
    setPending(p);
    try { onSaved(await api.updateSeries(series.id, { cover: p })); } catch (e) { toastError(e); } finally { setPending(null); }
  };

  return (
    <div className="space-y-6">
      <div className="grid gap-6 md:grid-cols-[minmax(0,300px)_1fr]">
        <div className="mx-auto w-full max-w-[280px] overflow-hidden rounded-xl border shadow-lg shadow-black/30">
          <CoverImage src={seriesFileUrl(series.id, series.cover)} ratio={9 / 16} size="lg" kicker={series.genre}
            title={series.title ?? "Untitled series"} />
        </div>
        <Card className="h-fit gap-4 p-4">
          <Field label="Cover prompt" htmlFor="cv-prompt" hint="Leave empty to build one from the series bible.">
            <Textarea id="cv-prompt" rows={5} value={prompt} placeholder="Dramatic poster: the heroine in a red gown, the CEO behind her, city lights at night…"
              onChange={(e) => { setPrompt(e.target.value); setTouched(true); }} />
          </Field>
          <div className="flex items-center justify-between gap-3 rounded-lg border p-3">
            <div className="space-y-0.5">
              <Label htmlFor="cv-faces">Use character faces</Label>
              <p className="text-xs text-muted-foreground">Feeds the lead portraits in so the cover matches the episodes.</p>
            </div>
            <Switch id="cv-faces" checked={useChars} onCheckedChange={setUseChars} />
          </div>
          <div className="flex flex-wrap gap-2">
            <Button disabled={busy} onClick={generate}><Sparkles /> Generate cover</Button>
            <FilePickButton variant="outline" accept="image/png,image/jpeg,image/webp" disabled={uploading} onFile={upload}>
              {uploading ? <LoaderCircle className="animate-spin" /> : <Upload />} Upload
            </FilePickButton>
          </div>
        </Card>
      </div>

      <section className="space-y-2">
        <h3 className="text-sm font-semibold">History</h3>
        {covers == null ? (
          <div className="grid grid-cols-3 gap-2 sm:grid-cols-5 lg:grid-cols-6">
            {[0, 1, 2].map((i) => <Skeleton key={i} className="aspect-[9/16] rounded-lg" />)}
          </div>
        ) : covers.length === 0 ? (
          <p className="flex items-center gap-2 text-sm text-muted-foreground"><ImageIcon className="size-4" /> No covers yet. Generate or upload one.</p>
        ) : (
          <div className="grid grid-cols-3 gap-2 sm:grid-cols-5 lg:grid-cols-6">
            {covers.map((p) => {
              const selected = p === series.cover;
              return (
                <Button key={p} variant="ghost" aria-label={selected ? "Selected cover" : "Use this cover"} aria-pressed={selected}
                  className={cn("h-auto overflow-hidden rounded-lg border-2 p-0 hover:bg-transparent", selected ? "border-primary" : "border-transparent")}
                  disabled={!!pending} onClick={() => select(p)}>
                  <AspectRatio ratio={9 / 16} className="relative w-full bg-muted">
                    <img src={seriesFileUrl(series.id, p)} alt="" loading="lazy" className="size-full object-cover" />
                    {selected && <span className="absolute top-1 right-1 rounded-full bg-primary p-0.5 text-primary-foreground"><Check className="size-3.5" /></span>}
                    {pending === p && <span className="absolute inset-0 flex items-center justify-center bg-black/50"><LoaderCircle className="animate-spin" /></span>}
                  </AspectRatio>
                </Button>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
