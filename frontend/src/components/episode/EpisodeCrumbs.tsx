import { ChevronLeft, ChevronRight } from "lucide-react";
import { Project, SeriesDetail } from "@/api";
import {
  Breadcrumb, BreadcrumbItem, BreadcrumbLink, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator,
} from "@/components/ui/breadcrumb";
import { Button } from "@/components/ui/button";
import { href } from "@/lib/router";

/** Series › <series title> › EP n (or Series › Standalone) with prev/next episode links. */
export function EpisodeCrumbs({ project, series }: { project: Project; series: SeriesDetail | null }) {
  const n = project.episode_number ?? 0;
  const prev = series?.episodes.find((e) => e.number === n - 1);
  const next = series?.episodes.find((e) => e.number === n + 1);
  return (
    <div className="flex items-center justify-between gap-2">
      <Breadcrumb className="min-w-0">
        <BreadcrumbList className="flex-nowrap">
          <BreadcrumbItem><BreadcrumbLink href={href("series")}>Series</BreadcrumbLink></BreadcrumbItem>
          <BreadcrumbSeparator />
          {project.series_id ? (
            <>
              <BreadcrumbItem className="min-w-0">
                <BreadcrumbLink href={href(`series/${project.series_id}`)} className="truncate">{series?.title ?? "Series"}</BreadcrumbLink>
              </BreadcrumbItem>
              <BreadcrumbSeparator />
              <BreadcrumbItem><BreadcrumbPage className="whitespace-nowrap">EP {n}</BreadcrumbPage></BreadcrumbItem>
            </>
          ) : (
            <BreadcrumbItem><BreadcrumbPage>Standalone drama</BreadcrumbPage></BreadcrumbItem>
          )}
        </BreadcrumbList>
      </Breadcrumb>
      {project.series_id && (
        <div className="flex shrink-0 gap-1">
          {prev ? (
            <Button asChild size="icon-sm" variant="outline"><a href={href(`episode/${prev.id}`)} aria-label={`EP ${prev.number}`}><ChevronLeft /></a></Button>
          ) : <Button size="icon-sm" variant="outline" disabled aria-label="No previous episode"><ChevronLeft /></Button>}
          {next ? (
            <Button asChild size="icon-sm" variant="outline"><a href={href(`episode/${next.id}`)} aria-label={`EP ${next.number}`}><ChevronRight /></a></Button>
          ) : <Button size="icon-sm" variant="outline" disabled aria-label="No next episode"><ChevronRight /></Button>}
        </div>
      )}
    </div>
  );
}
