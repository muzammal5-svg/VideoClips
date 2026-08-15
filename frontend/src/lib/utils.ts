import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatDuration(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = Math.floor(seconds % 60);
  if (h > 0) return `${h}:${pad(m)}:${pad(s)}`;
  return `${m}:${pad(s)}`;
}

function pad(n: number): string {
  return n.toString().padStart(2, "0");
}

export function formatRelativeTime(dateStr: string): string {
  const diff = Date.now() - new Date(dateStr).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  if (days < 7) return `${days}d ago`;
  return new Date(dateStr).toLocaleDateString();
}

export function statusLabel(status: string): string {
  const map: Record<string, string> = {
    pending: "Queued",
    downloading: "Downloading…",
    transcribing: "Transcribing…",
    analyzing: "Analyzing…",
    clipping: "Creating clips…",
    done: "Ready",
    error: "Failed",
  };
  return map[status] ?? status;
}

export function statusColor(status: string): string {
  const map: Record<string, string> = {
    pending: "text-zinc-400",
    downloading: "text-blue-400",
    transcribing: "text-violet-400",
    analyzing: "text-amber-400",
    clipping: "text-orange-400",
    done: "text-emerald-400",
    error: "text-red-400",
  };
  return map[status] ?? "text-zinc-400";
}

export function viralityColor(score: number): string {
  if (score >= 80) return "text-emerald-400";
  if (score >= 60) return "text-amber-400";
  if (score >= 40) return "text-orange-400";
  return "text-red-400";
}

export function aspectRatioLabel(ar: string): string {
  const map: Record<string, string> = {
    "9:16": "TikTok / Shorts",
    "1:1": "Instagram Feed",
    "16:9": "YouTube",
    "4:5": "IG Portrait",
  };
  return map[ar] ?? ar;
}
