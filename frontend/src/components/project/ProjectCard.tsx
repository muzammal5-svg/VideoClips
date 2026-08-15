"use client";
import Link from "next/link";
import { cn, formatRelativeTime, statusLabel, statusColor, formatDuration } from "@/lib/utils";
import { Badge } from "@/components/ui/Badge";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { Film, Clock, Scissors, AlertCircle } from "lucide-react";
import type { Project } from "@/types";

interface ProjectCardProps {
  project: Project;
}

const statusVariant: Record<string, "default" | "success" | "warning" | "error" | "info"> = {
  pending: "default",
  downloading: "info",
  transcribing: "info",
  analyzing: "warning",
  clipping: "warning",
  done: "success",
  error: "error",
};

export function ProjectCard({ project }: ProjectCardProps) {
  const isProcessing = !["done", "error"].includes(project.status);

  return (
    <Link href={`/projects/${project.id}`}>
      <div className={cn(
        "group flex flex-col gap-4 rounded-2xl border border-zinc-800 bg-zinc-900/60 p-5",
        "hover:border-zinc-600 hover:bg-zinc-900 transition-all cursor-pointer"
      )}>
        {/* Thumbnail placeholder */}
        <div className="relative aspect-video w-full rounded-xl bg-zinc-800 flex items-center justify-center overflow-hidden">
          <Film className="h-10 w-10 text-zinc-600" />
          {isProcessing && (
            <div className="absolute inset-0 bg-zinc-900/60 flex items-center justify-center">
              <div className="flex flex-col items-center gap-2 w-3/4">
                <p className={cn("text-xs font-medium", statusColor(project.status))}>
                  {statusLabel(project.status)}
                </p>
                <ProgressBar value={project.progress} />
              </div>
            </div>
          )}
        </div>

        {/* Info */}
        <div className="flex flex-col gap-2">
          <div className="flex items-start justify-between gap-2">
            <h3 className="font-medium text-zinc-100 text-sm leading-snug line-clamp-2 group-hover:text-white transition-colors">
              {project.title ?? project.source_filename ?? "Untitled Video"}
            </h3>
            <Badge variant={statusVariant[project.status] ?? "default"} className="shrink-0">
              {statusLabel(project.status)}
            </Badge>
          </div>

          <div className="flex items-center gap-3 text-xs text-zinc-500">
            {project.duration_seconds && (
              <span className="flex items-center gap-1">
                <Clock className="h-3 w-3" />
                {formatDuration(project.duration_seconds)}
              </span>
            )}
            <span className="flex items-center gap-1">
              <Scissors className="h-3 w-3" />
              {project.clip_count} clips
            </span>
            <span className="ml-auto">{formatRelativeTime(project.created_at)}</span>
          </div>

          {project.status === "error" && project.error_message && (
            <p className="flex items-center gap-1.5 text-xs text-red-400 mt-1">
              <AlertCircle className="h-3.5 w-3.5 shrink-0" />
              <span className="truncate">{project.error_message}</span>
            </p>
          )}
        </div>
      </div>
    </Link>
  );
}
