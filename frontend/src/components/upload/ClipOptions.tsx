"use client";
import { Input } from "@/components/ui/Input";

export interface ClipConfig {
  clip_count: number;
  min_clip_duration: number;
  max_clip_duration: number;
  clip_topic: string;
}

interface ClipOptionsProps {
  value: ClipConfig;
  onChange: (v: ClipConfig) => void;
  disabled?: boolean;
}

export function ClipOptions({ value, onChange, disabled }: ClipOptionsProps) {
  const set = (key: keyof ClipConfig, val: string | number) =>
    onChange({ ...value, [key]: val });

  return (
    <div className="grid grid-cols-2 gap-4">
      <div className="flex flex-col gap-1">
        <label className="text-sm font-medium text-zinc-300">Number of clips</label>
        <select
          value={value.clip_count}
          onChange={(e) => set("clip_count", Number(e.target.value))}
          disabled={disabled}
          className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:ring-2 focus:ring-brand-500"
        >
          {[3, 5, 8, 10, 15].map((n) => (
            <option key={n} value={n}>{n} clips</option>
          ))}
        </select>
      </div>

      <div className="flex flex-col gap-1">
        <label className="text-sm font-medium text-zinc-300">Clip length</label>
        <select
          value={`${value.min_clip_duration}-${value.max_clip_duration}`}
          onChange={(e) => {
            const [min, max] = e.target.value.split("-").map(Number);
            onChange({ ...value, min_clip_duration: min, max_clip_duration: max });
          }}
          disabled={disabled}
          className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:ring-2 focus:ring-brand-500"
        >
          <option value="15-30">15–30s (Short)</option>
          <option value="30-60">30–60s (Standard)</option>
          <option value="30-90">30–90s (Long)</option>
          <option value="60-90">60–90s (Extended)</option>
        </select>
      </div>

      <div className="col-span-2">
        <Input
          label="Focus topic (optional)"
          placeholder='e.g. "pricing", "best moments", "funny parts"'
          value={value.clip_topic}
          onChange={(e) => set("clip_topic", e.target.value)}
          disabled={disabled}
        />
      </div>
    </div>
  );
}
