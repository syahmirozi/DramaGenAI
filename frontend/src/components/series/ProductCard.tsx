// Ads: the product brief (text), product photos (the first is the reference in every product shot) and the
// logo (end card). Used as the series' Product tab and on a standalone ad's page.
import { useEffect, useState } from "react";
import { ImagePlus, LoaderCircle, Save, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { AdBrief, EMPTY_BRIEF } from "@/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { BriefFields, FilePickButton, toastError } from "./shared";

const ACCEPT = "image/png,image/jpeg,image/webp";

export function ProductCard({ brief, busy, url, saveBrief, upload, remove }: {
  brief?: AdBrief | null;
  busy: boolean;
  url: (rel: string) => string;
  saveBrief: (b: AdBrief) => Promise<void>;
  upload: (what: "photo" | "logo", f: File) => Promise<void>;
  remove: (rel: string) => Promise<void>;
}) {
  const [draft, setDraft] = useState<AdBrief>(brief ?? EMPTY_BRIEF);
  const [working, setWorking] = useState<string | null>(null);
  // photos/logo follow the saved brief; typed text is kept until saved
  useEffect(() => { setDraft((d) => ({ ...(brief ?? EMPTY_BRIEF), ...pickText(d) })); }, [brief]);
  const cur = brief ?? EMPTY_BRIEF;
  const dirty = TEXT.some((k) => (draft[k] ?? "") !== (cur[k] ?? ""));

  const act = async (key: string, fn: () => Promise<void>, ok?: string) => {
    setWorking(key);
    try { await fn(); if (ok) toast.success(ok); } catch (e) { toastError(e); } finally { setWorking(null); }
  };
  const off = busy || !!working;
  const files = [...cur.photos.map((p, i) => ({ rel: p, label: i === 0 ? "Reference" : `Photo ${i + 1}` })),
    ...(cur.logo ? [{ rel: cur.logo, label: "Logo" }] : [])];

  return (
    <Card>
      <CardHeader>
        <CardTitle>Product</CardTitle>
        <CardDescription>
          The first photo is the reference in every shot that shows the product (with Qwen-Image-Edit on this PC or an image
          model on the server; SDXL only reads the description). The logo and call to action make the end card.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        <div className="grid grid-cols-3 gap-2 sm:grid-cols-5">
          {files.map((x) => (
            <div key={x.rel} className="group relative overflow-hidden rounded-lg border bg-muted">
              <img src={url(x.rel)} alt={x.label} className="aspect-square w-full object-contain" />
              <Badge variant="secondary" className="absolute top-1 left-1">{x.label}</Badge>
              <Button size="icon-xs" variant="destructive" className="absolute top-1 right-1" disabled={off}
                title="Take it out of the brief (the file is kept)" onClick={() => act(x.rel, () => remove(x.rel))}>
                {working === x.rel ? <LoaderCircle className="animate-spin" /> : <Trash2 />}
              </Button>
            </div>
          ))}
          {!files.length && <p className="col-span-full text-sm text-muted-foreground">No photos yet.</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          <FilePickButton accept={ACCEPT} variant="outline" size="sm" disabled={off}
            onFile={(f) => act("photo", () => upload("photo", f), "Photo added")}>
            {working === "photo" ? <LoaderCircle className="animate-spin" /> : <ImagePlus />} Add product photo
          </FilePickButton>
          <FilePickButton accept={ACCEPT} variant="outline" size="sm" disabled={off}
            onFile={(f) => act("logo", () => upload("logo", f), "Logo saved")}>
            {working === "logo" ? <LoaderCircle className="animate-spin" /> : <ImagePlus />} {cur.logo ? "Replace logo" : "Add logo"}
          </FilePickButton>
        </div>
        <BriefFields idPrefix="pc" value={draft} onChange={setDraft} />
        <div className="flex justify-end">
          <Button size="sm" disabled={off || !dirty} onClick={() => act("save", () => saveBrief({ ...cur, ...pickText(draft) }), "Brief saved")}>
            {working === "save" ? <LoaderCircle className="animate-spin" /> : <Save />} Save brief
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

const TEXT = ["product", "brand", "description", "selling_points", "audience", "cta"] as const;

/** The text fields of a brief. */
function pickText(d: AdBrief): Partial<AdBrief> {
  return Object.fromEntries(TEXT.map((k) => [k, d[k] ?? ""]));
}
