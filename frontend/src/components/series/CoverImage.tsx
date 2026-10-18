import { ReactNode } from "react";
import { Clapperboard } from "lucide-react";
import { AspectRatio } from "@/components/ui/aspect-ratio";
import { cn } from "@/lib/utils";

/** Cover art with the title overlaid on a bottom gradient (as it appears when posted). */
export function CoverImage({ src, title, kicker, ratio = 3 / 4, size = "sm", children, className }:
  { src?: string; title?: ReactNode; kicker?: ReactNode; ratio?: number; size?: "sm" | "lg"; children?: ReactNode; className?: string }) {
  return (
    <AspectRatio ratio={ratio} className={cn("relative overflow-hidden bg-muted", className)}>
      {src ? (
        <img src={src} alt="" loading="lazy" className="size-full object-cover" />
      ) : (
        <div className="flex size-full items-center justify-center bg-linear-to-br from-primary/25 via-muted to-chart-5/20">
          <Clapperboard className={cn("text-muted-foreground/60", size === "lg" ? "size-16" : "size-10")} />
        </div>
      )}
      {(title || kicker) && (
        <div className={cn("absolute inset-x-0 bottom-0 bg-linear-to-t from-black/85 via-black/45 to-transparent",
          size === "lg" ? "p-5 pt-16" : "p-3 pt-10")}>
          {kicker && <div className="text-[10px] font-semibold tracking-wider text-primary uppercase">{kicker}</div>}
          <div className={cn("leading-tight font-bold text-white drop-shadow",
            size === "lg" ? "text-2xl" : "line-clamp-2 text-sm")}>{title}</div>
        </div>
      )}
      {children}
    </AspectRatio>
  );
}
