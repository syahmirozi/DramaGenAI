import { Check, ImageOff } from "lucide-react";
import { fileUrl } from "@/api";
import { AspectRatio } from "@/components/ui/aspect-ratio";
import { cn } from "@/lib/utils";

export interface ThumbOption { path: string; url?: string; label?: string }

/** Grid of candidate thumbnails (keyframes + series cover); `null` = automatic. */
export function ThumbnailPicker({ projectId, options, value, onChange, disabled }:
  { projectId: string; options: ThumbOption[]; value?: string | null; onChange: (v: string | null) => void; disabled?: boolean }) {
  const tile = (key: string, selected: boolean, onClick: () => void, body: React.ReactNode, label?: string) => (
    <button key={key} type="button" disabled={disabled} onClick={onClick} aria-pressed={selected} title={label}
      className={cn("relative overflow-hidden rounded-md border bg-muted ring-offset-2 ring-offset-background transition disabled:opacity-60",
        selected ? "ring-2 ring-primary" : "hover:border-foreground/40")}>
      <AspectRatio ratio={9 / 16}>{body}</AspectRatio>
      {selected && <span className="absolute top-1 right-1 rounded-full bg-primary p-0.5 text-primary-foreground"><Check className="size-3" /></span>}
      {label && <span className="absolute inset-x-0 bottom-0 truncate bg-black/60 px-1 py-0.5 text-[10px] text-white">{label}</span>}
    </button>
  );
  return (
    <div className="grid grid-cols-4 gap-2 @md:grid-cols-6 @3xl:grid-cols-8">
      {tile("auto", !value, () => onChange(null),
        <div className="flex size-full flex-col items-center justify-center gap-1 p-1 text-center text-[10px] text-muted-foreground">
          <ImageOff className="size-4" />Auto
        </div>)}
      {options.map((o) => tile(o.path, value === o.path, () => onChange(o.path),
        <img src={o.url ?? fileUrl(projectId, o.path)} alt="" loading="lazy" className="size-full object-cover" />, o.label))}
    </div>
  );
}
