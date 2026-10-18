import { fmtSeconds, MetricRecord } from "@/api";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { EmptyState, JobStatusBadge } from "./common";
import { fmtAgo, fmtDate } from "./useFetch";

interface Props { rows: MetricRecord[]; titleOf: (id?: string | null) => string; hrefOf: (id: string) => string }

function Owner({ id, titleOf, hrefOf }: { id?: string | null } & Omit<Props, "rows">) {
  if (!id) return <span className="text-muted-foreground">—</span>;
  return <a href={hrefOf(id)} className="truncate hover:text-primary hover:underline">{titleOf(id)}</a>;
}

export function RecentJobs({ rows, titleOf, hrefOf }: Props) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Recent jobs</CardTitle>
        <CardDescription>Latest finished jobs in this period</CardDescription>
      </CardHeader>
      <CardContent>
        {!rows.length ? <EmptyState>No jobs recorded yet.</EmptyState> : <>
          <ul className="divide-y md:hidden">
            {rows.map((j, i) => (
              <li key={j.job_id ?? i} className="flex items-center gap-3 py-2.5">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2 text-sm"><span className="font-medium">{j.kind}</span><JobStatusBadge status={j.status} /></div>
                  <div className="truncate text-xs text-muted-foreground"><Owner id={j.project_id} titleOf={titleOf} hrefOf={hrefOf} /></div>
                </div>
                <div className="shrink-0 text-right text-xs">
                  <div className="tabular-nums">{fmtSeconds(j.run_s ?? 0)}</div>
                  <div className="text-muted-foreground">{fmtAgo(j.ts)}</div>
                </div>
              </li>
            ))}
          </ul>
          <div className="hidden md:block">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Status</TableHead><TableHead>Kind</TableHead><TableHead>Project</TableHead>
                  <TableHead className="text-right">Queued</TableHead><TableHead className="text-right">Run time</TableHead><TableHead>When</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((j, i) => (
                  <TableRow key={j.job_id ?? i}>
                    <TableCell><JobStatusBadge status={j.status} /></TableCell>
                    <TableCell className="font-medium">{j.kind}</TableCell>
                    <TableCell className="max-w-64 truncate"><Owner id={j.project_id} titleOf={titleOf} hrefOf={hrefOf} /></TableCell>
                    <TableCell className="text-right text-muted-foreground tabular-nums">{fmtSeconds(j.queued_s ?? 0)}</TableCell>
                    <TableCell className="text-right tabular-nums">{fmtSeconds(j.run_s ?? 0)}</TableCell>
                    <TableCell className="text-muted-foreground" title={fmtDate(j.ts)}>{fmtAgo(j.ts)}</TableCell>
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

export function ErrorsList({ rows, titleOf, hrefOf }: Props) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Errors</CardTitle>
        <CardDescription>{rows.length ? `${rows.length} failed jobs or steps — tap to read the error` : "Failures show up here"}</CardDescription>
      </CardHeader>
      <CardContent>
        {!rows.length ? <EmptyState>No errors in this period.</EmptyState> : (
          <Accordion type="multiple" className="w-full">
            {rows.map((e, i) => (
              <AccordionItem key={`${e.ts}-${i}`} value={String(i)}>
                <AccordionTrigger className="py-3 hover:no-underline">
                  <div className="min-w-0 text-left">
                    <div className="truncate text-sm font-medium">{e.kind ?? e.stage ?? e.type}{e.model ? ` · ${e.model}` : ""}</div>
                    <div className="truncate text-xs font-normal text-muted-foreground">{titleOf(e.project_id)} · {fmtAgo(e.ts)}</div>
                  </div>
                </AccordionTrigger>
                <AccordionContent className="space-y-2">
                  <pre className="max-h-64 overflow-auto rounded-md bg-muted/50 p-3 font-mono text-xs whitespace-pre-wrap break-words text-destructive">
                    {e.error || "No error text recorded."}
                  </pre>
                  <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                    <span>{fmtDate(e.ts)}</span>
                    {e.item && <span>item {e.item}</span>}
                    {e.project_id && <a className="text-primary hover:underline" href={hrefOf(e.project_id)}>Open project</a>}
                  </div>
                </AccordionContent>
              </AccordionItem>
            ))}
          </Accordion>
        )}
      </CardContent>
    </Card>
  );
}
