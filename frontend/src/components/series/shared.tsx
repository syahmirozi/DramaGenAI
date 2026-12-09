// Small building blocks shared by the Series, Episode and Settings pages.
import { ComponentProps, ReactNode, useRef, useState } from "react";
import { toast } from "sonner";
import { AdBrief, Format, FORMATS, GENRES, Style, VideoMode } from "@/api";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Slider } from "@/components/ui/slider";
import { Textarea } from "@/components/ui/textarea";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { cn } from "@/lib/utils";
import { modeHint, useVideoModes, videoModeInfo } from "@/lib/videoModes";

export const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
export const toastError = (e: unknown) => { toast.error(errText(e)); };

export const modeLabel = (m: VideoMode) => videoModeInfo(m)?.label ?? m;

export function timeAgo(iso?: string | null) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  if (s < 86400 * 7) return `${Math.floor(s / 86400)}d ago`;
  return new Date(iso).toLocaleDateString();
}

/** Label + control + optional hint. */
export function Field({ label, htmlFor, hint, className, children }:
  { label: ReactNode; htmlFor?: string; hint?: ReactNode; className?: string; children: ReactNode }) {
  return (
    <div className={cn("grid min-w-0 gap-1.5", className)}>
      <Label htmlFor={htmlFor}>{label}</Label>
      {children}
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

/** shadcn Button that opens a hidden file input. */
export function FilePickButton({ accept, onFile, children, ...btn }:
  { accept: string; onFile: (f: File) => void } & Omit<ComponentProps<typeof Button>, "onClick">) {
  const ref = useRef<HTMLInputElement>(null);
  return (
    <>
      <input ref={ref} type="file" accept={accept} className="hidden"
        onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) onFile(f); }} />
      <Button type="button" {...btn} onClick={() => ref.current?.click()}>{children}</Button>
    </>
  );
}

/** Button guarded by an AlertDialog (destructive or expensive actions). */
export function ConfirmButton({ title, description, confirmLabel = "Continue", destructive, onConfirm, children, ...btn }:
  { title: string; description: ReactNode; confirmLabel?: string; destructive?: boolean; onConfirm: () => void } &
  Omit<ComponentProps<typeof Button>, "onClick">) {
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild><Button type="button" {...btn}>{children}</Button></AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription>{description}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction variant={destructive ? "destructive" : "default"} onClick={onConfirm}>{confirmLabel}</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

/** Video mode picker as radio cards with timing/price hints: this PC, then the user's servers, then cloud (paid). */
export function VideoModeRadio({ value, onChange, disabled, id = "vm" }:
  { value: VideoMode; onChange: (v: VideoMode) => void; disabled?: boolean; id?: string }) {
  const modes = useVideoModes();
  const groups = [
    { title: "On this PC", items: modes.filter((m) => m.kind === "pan" || m.kind === "local") },
    { title: "Your servers", items: modes.filter((m) => m.kind === "server") },
    { title: "Cloud · paid per clip", items: modes.filter((m) => m.kind === "cloud") },
  ].filter((g) => g.items.length);
  return (
    <RadioGroup value={value} onValueChange={(v) => onChange(v as VideoMode)} disabled={disabled} className="grid gap-3">
      {groups.map((g) => (
        <div key={g.title} className="grid gap-2">
          {groups.length > 1 && <span className="text-xs font-medium text-muted-foreground">{g.title}</span>}
          <div className="grid gap-2 sm:grid-cols-2">
            {g.items.map((m) => (
              <Label key={m.key} htmlFor={`${id}-${m.key}`}
                className={cn("cursor-pointer items-start gap-3 rounded-lg border p-3 font-normal transition-colors hover:bg-accent/40 has-[[data-state=checked]]:border-primary has-[[data-state=checked]]:bg-primary/10",
                  !m.available && "cursor-not-allowed opacity-60")}>
                <RadioGroupItem id={`${id}-${m.key}`} value={m.key} disabled={!m.available && m.key !== value} className="mt-0.5" />
                <span className="grid gap-1">
                  <span className="flex flex-wrap items-center gap-1.5 font-medium">
                    {m.label}
                    {m.scene && <Badge variant="secondary" className="text-[10px]">Scene · lip-sync</Badge>}
                  </span>
                  <span className="text-xs text-muted-foreground">{modeHint(m)}</span>
                </span>
              </Label>
            ))}
          </div>
        </div>
      ))}
    </RadioGroup>
  );
}

export function StyleToggle({ value, onChange, disabled }: { value: Style; onChange: (v: Style) => void; disabled?: boolean }) {
  return (
    <ToggleGroup type="single" variant="outline" value={value} disabled={disabled} className="w-full"
      onValueChange={(v) => v && onChange(v as Style)}>
      <ToggleGroupItem value="realistic" className="flex-1">Realistic</ToggleGroupItem>
      <ToggleGroupItem value="anime" className="flex-1">Anime</ToggleGroupItem>
    </ToggleGroup>
  );
}

const CUSTOM = "__custom";

/** What to make: drama, ad, documentary or narrated story. */
export function FormatField({ value, onChange, id }: { value: Format; onChange: (v: Format) => void; id?: string }) {
  const hint = FORMATS.find((x) => x.key === value)?.hint;
  return (
    <div className="grid gap-1.5">
      <Select value={value} onValueChange={(v) => onChange(v as Format)}>
        <SelectTrigger id={id} className="w-full"><SelectValue /></SelectTrigger>
        <SelectContent>
          {FORMATS.map((x) => <SelectItem key={x.key} value={x.key}>{x.label}</SelectItem>)}
        </SelectContent>
      </Select>
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

export const genresFor = (f?: Format) => FORMATS.find((x) => x.key === (f ?? "drama"))?.genres ?? GENRES;

/** The ad brief's text fields (photos and logo are uploaded on the series / video page). */
export function BriefFields({ value, onChange, idPrefix = "brief" }:
  { value: AdBrief; onChange: (b: AdBrief) => void; idPrefix?: string }) {
  const set = <K extends keyof AdBrief>(k: K, v: AdBrief[K]) => onChange({ ...value, [k]: v });
  const one = (k: "product" | "brand" | "audience" | "cta", label: string, ph: string) => (
    <Field label={label} htmlFor={`${idPrefix}-${k}`}>
      <Input id={`${idPrefix}-${k}`} value={value[k]} placeholder={ph} onChange={(e) => set(k, e.target.value)} />
    </Field>
  );
  return (
    <div className="grid gap-3">
      <div className="grid gap-3 sm:grid-cols-2">
        {one("product", "Product", "GlowCup smart mug")}
        {one("brand", "Brand", "Lumo")}
      </div>
      <Field label="What it is / looks like" htmlFor={`${idPrefix}-description`} hint="Helps when there is no photo, and keeps the look right.">
        <Textarea id={`${idPrefix}-description`} rows={2} value={value.description} placeholder="A matte white mug with a ring of soft blue light at the base"
          onChange={(e) => set("description", e.target.value)} />
      </Field>
      <Field label="Selling points" htmlFor={`${idPrefix}-points`}>
        <Textarea id={`${idPrefix}-points`} rows={2} value={value.selling_points} placeholder="Keeps coffee hot for 3 hours; charges on its coaster"
          onChange={(e) => set("selling_points", e.target.value)} />
      </Field>
      <div className="grid gap-3 sm:grid-cols-2">
        {one("audience", "Audience", "busy office workers")}
        {one("cta", "Call to action (end card)", "Get yours at lumo.shop")}
      </div>
    </div>
  );
}

/** Genre Select with an "Other…" free-text option; `options` = the format's genres. */
export function GenreField({ value, onChange, id, options = GENRES }:
  { value: string; onChange: (v: string) => void; id?: string; options?: string[] }) {
  const [custom, setCustom] = useState(!options.includes(value));
  return (
    <div className="grid gap-2">
      <Select value={custom ? CUSTOM : value} onValueChange={(v) => {
        if (v === CUSTOM) { setCustom(true); onChange(""); } else { setCustom(false); onChange(v); }
      }}>
        <SelectTrigger id={id} className="w-full"><SelectValue placeholder="Genre" /></SelectTrigger>
        <SelectContent>
          {options.map((g) => <SelectItem key={g} value={g} className="capitalize">{g}</SelectItem>)}
          <SelectItem value={CUSTOM}>Other…</SelectItem>
        </SelectContent>
      </Select>
      {custom && <Input autoFocus placeholder="e.g. mafia romance" value={value} onChange={(e) => onChange(e.target.value)} />}
    </div>
  );
}

/** Slider plus a number box for exact values (phone-friendly). */
export function NumberSlider({ value, onChange, min, max, step = 1, unit, id }:
  { value: number; onChange: (v: number) => void; min: number; max: number; step?: number; unit?: string; id?: string }) {
  const [text, setText] = useState<string | null>(null);  // while typing
  const clamp = (v: number) => Math.min(max, Math.max(min, Math.round(v)));
  return (
    <div className="flex items-center gap-3">
      <Slider min={min} max={max} step={step} value={[value]} onValueChange={([v]) => onChange(v)} className="flex-1 py-2" />
      <div className="flex items-center gap-1">
        <Input id={id} type="number" inputMode="numeric" min={min} max={max} value={text ?? value} className="h-9 w-[4.5rem] text-right"
          onChange={(e) => {
            setText(e.target.value);
            const v = +e.target.value;
            if (e.target.value !== "" && v >= min && v <= max) onChange(Math.round(v));
          }}
          onBlur={() => { if (text != null && text !== "") onChange(clamp(+text)); setText(null); }} />
        {unit && <span className="text-sm text-muted-foreground">{unit}</span>}
      </div>
    </div>
  );
}
