import { KeyboardEvent, useState } from "react";
import { X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";

const norm = (t: string) => t.replace(/^#+/, "").replace(/[^\p{L}\p{N}_]/gu, "");

/** Hashtags typed comma/space separated, shown as removable badges; stored as "#tag". */
export function HashtagInput({ id, value, onChange, disabled }:
  { id?: string; value: string[]; onChange: (v: string[]) => void; disabled?: boolean }) {
  const [text, setText] = useState("");
  const commit = (raw: string) => {
    const add = raw.split(/[\s,]+/).map(norm).filter(Boolean).map((t) => `#${t}`);
    if (add.length) {
      const seen = new Set(value.map((v) => v.toLowerCase()));
      onChange([...value, ...add.filter((t) => !seen.has(t.toLowerCase()) && seen.add(t.toLowerCase()))]);
    }
    setText("");
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" || e.key === "," || e.key === " ") { e.preventDefault(); commit(text); }
    else if (e.key === "Backspace" && !text && value.length) onChange(value.slice(0, -1));
  };
  return (
    <div className="space-y-2">
      <Input id={id} value={text} disabled={disabled} placeholder="#drama #revenge (comma or space separated)"
        onChange={(e) => (/[\s,]/.test(e.target.value) ? commit(e.target.value) : setText(e.target.value))}
        onKeyDown={onKey} onBlur={() => text && commit(text)} enterKeyHint="done" />
      {!!value.length && (
        <div className="flex flex-wrap gap-1.5">
          {value.map((t) => (
            <Badge key={t} variant="secondary" className="gap-1 py-1 pr-1 pl-2 text-xs">
              {t.startsWith("#") ? t : `#${t}`}
              <button type="button" disabled={disabled} aria-label={`Remove ${t}`} onClick={() => onChange(value.filter((v) => v !== t))}
                className="rounded-full p-0.5 hover:bg-background/60 disabled:opacity-50"><X className="size-3" /></button>
            </Badge>
          ))}
        </div>
      )}
    </div>
  );
}
