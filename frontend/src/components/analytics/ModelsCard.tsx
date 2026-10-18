import { ReactNode } from "react";
import { Bot, Clapperboard, Eye, Image, Mic } from "lucide-react";
import { ModelsInfo } from "@/api";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiUnavailable } from "./common";

function Row({ icon, label, children }: { icon: ReactNode; label: string; children: ReactNode }) {
  return (
    <div className="flex gap-3 py-3 first:pt-0 last:pb-0">
      <div className="mt-0.5 text-muted-foreground [&>svg]:size-4">{icon}</div>
      <div className="min-w-0 flex-1 space-y-1">
        <div className="text-xs text-muted-foreground">{label}</div>
        <div className="text-sm">{children}</div>
      </div>
    </div>
  );
}

const Mono = ({ children }: { children: ReactNode }) => <span className="font-mono text-xs wrap-anywhere">{children}</span>;

/** Which models the pipeline uses right now. */
export function ModelsCard({ data, error }: { data?: ModelsInfo; error?: Error }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Models</CardTitle>
        <CardDescription>What each stage runs with the current settings</CardDescription>
      </CardHeader>
      <CardContent>
        {error && !data ? <ApiUnavailable error={error} /> : !data ? <Skeleton className="h-48 w-full" /> : (
          <div className="divide-y">
            <Row icon={<Bot />} label="Script writer">
              <Badge variant="outline" className="mr-2 capitalize">{data.script.provider}</Badge><Mono>{data.script.model}</Mono>
            </Row>
            <Row icon={<Eye />} label="Vision QC"><Mono>{data.vision}</Mono></Row>
            <Row icon={<Image />} label="Image checkpoints">
              <div className="space-y-1">
                {data.image.map((i) => (
                  <div key={i.style} className="flex items-baseline gap-2">
                    <span className="w-20 shrink-0 capitalize text-muted-foreground">{i.style}</span><Mono>{i.checkpoint}</Mono>
                  </div>
                ))}
              </div>
            </Row>
            <Row icon={<Clapperboard />} label="Video models">
              <div className="space-y-1.5">
                {data.video.map((v) => (
                  <div key={v.key} className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <span className="font-medium">{v.label}</span>
                    <Badge variant="secondary" className="font-mono text-[10px]">{v.key}</Badge>
                    <span className="text-xs text-muted-foreground">{v.fps} fps · max {v.max_s}s</span>
                  </div>
                ))}
              </div>
            </Row>
            <Row icon={<Mic />} label="Text to speech">
              <span className="font-medium capitalize">{data.tts.engine}</span>
              <span className="text-muted-foreground"> · {data.tts.voices.length} voices</span>
              <Separator className="my-2" />
              <div className="flex flex-wrap gap-1">
                {data.tts.voices.map((v) => <Badge key={v} variant="outline" className="font-mono text-[10px]">{v}</Badge>)}
              </div>
            </Row>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
