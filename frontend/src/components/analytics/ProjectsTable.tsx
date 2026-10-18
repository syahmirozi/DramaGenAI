import { fmtSeconds, ProjectStat } from "@/api";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { href } from "@/lib/router";
import { EmptyState } from "./common";
import { fmtAgo } from "./useFetch";

export const seriesLabel = (titles: Record<string, string>, sid?: string | null, ep?: number | null) =>
  sid ? `${titles[sid] ?? sid}${ep ? ` · EP ${ep}` : ""}` : "Standalone";

/** Link for a metrics owner id: series-level jobs use the series id. */
export const ownerHref = (titles: Record<string, string>, id: string) =>
  href(id in titles ? `series/${id}` : `episode/${id}`);

function Models({ models }: { models: string[] }) {
  return (
    <div className="flex flex-wrap gap-1">
      {models.map((m) => <Badge key={m} variant="secondary" className="font-mono text-[10px]">{m}</Badge>)}
    </div>
  );
}

/** Run time per episode/project for the selected period. */
export function ProjectsTable({ rows, seriesTitles }: { rows: ProjectStat[]; seriesTitles: Record<string, string> }) {
  const sorted = [...rows].sort((a, b) => (b.last_ts ?? "").localeCompare(a.last_ts ?? ""));
  return (
    <Card>
      <CardHeader>
        <CardTitle>Episodes &amp; dramas</CardTitle>
        <CardDescription>Compute spent per project in this period</CardDescription>
      </CardHeader>
      <CardContent>
        {!sorted.length ? <EmptyState>No project activity in this period.</EmptyState> : <>
          {/* phone: cards */}
          <div className="space-y-2 md:hidden">
            {sorted.map((p) => (
              <a key={p.project_id} href={ownerHref(seriesTitles, p.project_id)}
                className="block space-y-1.5 rounded-lg border p-3 transition-colors hover:bg-accent/50">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="truncate font-medium">{p.title || p.project_id}</div>
                    <div className="truncate text-xs text-muted-foreground">{seriesLabel(seriesTitles, p.series_id, p.episode_number)}</div>
                  </div>
                  <div className="shrink-0 text-right">
                    <div className="font-semibold tabular-nums">{fmtSeconds(p.run_s)}</div>
                    <div className="text-xs text-muted-foreground">{fmtAgo(p.last_ts)}</div>
                  </div>
                </div>
                <div className="text-xs text-muted-foreground">{p.jobs} jobs · {p.steps} steps</div>
                <Models models={p.models} />
              </a>
            ))}
          </div>
          {/* desktop: table */}
          <div className="hidden md:block">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Title</TableHead><TableHead>Series</TableHead>
                  <TableHead className="text-right">Run time</TableHead><TableHead className="text-right">Steps</TableHead>
                  <TableHead className="text-right">Jobs</TableHead><TableHead>Models</TableHead><TableHead>Last run</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {sorted.map((p) => (
                  <TableRow key={p.project_id}>
                    <TableCell className="max-w-56 truncate font-medium">
                      <a className="hover:text-primary hover:underline" href={ownerHref(seriesTitles, p.project_id)}>{p.title || p.project_id}</a>
                    </TableCell>
                    <TableCell className="max-w-44 truncate text-muted-foreground">{seriesLabel(seriesTitles, p.series_id, p.episode_number)}</TableCell>
                    <TableCell className="text-right tabular-nums">{fmtSeconds(p.run_s)}</TableCell>
                    <TableCell className="text-right tabular-nums">{p.steps}</TableCell>
                    <TableCell className="text-right tabular-nums">{p.jobs}</TableCell>
                    <TableCell className="max-w-72 whitespace-normal"><Models models={p.models} /></TableCell>
                    <TableCell className="text-muted-foreground">{fmtAgo(p.last_ts)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </>}
      </CardContent>
    </Card>
  );
}
