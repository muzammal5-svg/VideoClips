"use client";
import Link from "next/link";
import { useState } from "react";
import { formatDuration, viralityColor } from "@/lib/utils";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { clipsApi } from "@/lib/api";
import { Download, Play, Pencil, Zap, Clock, Loader2, AlertTriangle } from "lucide-react";
import type { Clip } from "@/types";

interface ClipCardProps {
  clip: Clip;
  projectId: string;
}

const renderBadge = (status: string) => {
  if (status === "done") return <Badge variant="success">Ready</Badge>;
  if (status === "rendering") return <Badge variant="info">Rendering…</Badge>;
  if (status === "error") return <Badge variant="error">Failed</Badge>;
  return <Badge variant="default">Pending</Badge>;
};

export function ClipCard({ clip, projectId }: ClipCardProps) {
  const isReady = clip.render_status === "done";
  const isFailed = clip.render_status === "error";
  const [thumbErr, setThumbErr] = useState(false);

  // Use the proxy thumbnail URL (auth is handled server-side via cookie)
  const thumbUrl = isReady ? clipsApi.thumbnailUrl(clip.id) : null;

  return (
    <div className="group flex flex-col rounded-2xl border border-zinc-800 bg-zinc-900/60 overflow-hidden hover:border-zinc-600 transition-all">
      {/* Thumbnail — the whole poster opens the editor */}
      <Link href={`/projects/${projectId}/clip/${clip.id}`}>
        <div className="relative aspect-[9/16] bg-zinc-800 flex items-center justify-center overflow-hidden">
          {thumbUrl && !thumbErr ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={thumbUrl}
              alt={`Clip ${clip.index + 1} thumbnail`}
              className="w-full h-full object-cover"
              onError={() => setThumbErr(true)}
            />
          ) : (
            <div className="flex flex-col items-center gap-2">
              {isFailed ? (
                <AlertTriangle className="h-8 w-8 text-red-400" />
              ) : clip.render_status === "rendering" ? (
                <Loader2 className="h-8 w-8 text-zinc-500 animate-spin" />
              ) : (
                <Play className="h-8 w-8 text-zinc-600" />
              )}
            </div>
          )}

          {/* Virality score */}
          <div className="absolute top-2 left-2 flex items-center gap-1 rounded-full bg-black/70 px-2 py-0.5 text-xs font-bold backdrop-blur-sm">
            <Zap className="h-3 w-3 text-amber-400" />
            <span className={viralityColor(clip.virality_score)}>
              {clip.virality_score}
            </span>
          </div>

          {/* Render status badge */}
          <div className="absolute top-2 right-2">
            {renderBadge(clip.render_status)}
          </div>
        </div>
      </Link>

      {/* Body */}
      <div className="flex flex-col gap-3 p-4">
        {/* A failed render must say why — invisible errors are the bug this UI shipped with. */}
        {isFailed && clip.error_message && (
          <p className="text-xs text-red-300/90 leading-relaxed line-clamp-2">
            {clip.error_message}
          </p>
        )}

        <div className="flex items-center gap-2 text-xs text-zinc-500">
          <Clock className="h-3 w-3" />
          <span>
            {formatDuration(clip.start_time)} → {formatDuration(clip.end_time)}
          </span>
          <span className="ml-auto font-medium text-zinc-400">
            {formatDuration(clip.duration)}
          </span>
        </div>

        {clip.reason && (
          <p className="text-xs text-zinc-400 leading-relaxed line-clamp-2">
            {clip.reason}
          </p>
        )}

        {clip.suggested_caption && (
          <p className="text-xs text-zinc-300 line-clamp-2 italic">
            &ldquo;{clip.suggested_caption}&rdquo;
          </p>
        )}

        {clip.hashtags && clip.hashtags.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {clip.hashtags.map((tag) => (
              <span key={tag} className="text-xs text-brand-400">
                {tag}
              </span>
            ))}
          </div>
        )}

        {/* Actions */}
        <div className="flex gap-2 mt-1">
          <Link href={`/projects/${projectId}/clip/${clip.id}`} className="flex-1">
            <Button variant="secondary" size="sm" className="w-full">
              <Pencil className="h-3.5 w-3.5" />
              Edit
            </Button>
          </Link>
          {isReady && (
            // No filename here — the backend's Content-Disposition already names
            // it after the project ("My_Video_clip1.mp4").
            <a href={clipsApi.downloadUrl(clip.id)} download className="inline-flex">
              <Button variant="primary" size="sm" title="Download MP4">
                <Download className="h-3.5 w-3.5" />
              </Button>
            </a>
          )}
        </div>
      </div>
    </div>
  );
}
