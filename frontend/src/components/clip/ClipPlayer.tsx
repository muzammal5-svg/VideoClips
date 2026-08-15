"use client";
import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Loader2, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/utils";
import type { Clip } from "@/types";
import { clipsApi } from "@/lib/api";

/**
 * Clip player.
 *
 * A bare `<video src>` fails silently: if the file is missing, still rendering,
 * or not decodable, the user gets a black rectangle and no explanation. This
 * reads the render status and the element's own MediaError so every failure has
 * a message and, where it makes sense, a way forward.
 */

interface ClipPlayerProps {
  clip: Clip;
  className?: string;
  autoPlay?: boolean;
  /**
   * Re-run the render. Given a handler, a failed clip offers a retry button
   * instead of being a dead end.
   */
  onRerender?: () => void | Promise<void>;
}

type PlayerState = "loading" | "ready" | "failed";

/** MediaError codes are numeric; these are the messages worth showing. */
function describeMediaError(error: MediaError | null): string {
  switch (error?.code) {
    case MediaError.MEDIA_ERR_ABORTED:
      return "Playback was cancelled.";
    case MediaError.MEDIA_ERR_NETWORK:
      return "The connection dropped while loading this clip.";
    case MediaError.MEDIA_ERR_DECODE:
      return "This file is corrupt and can't be decoded.";
    case MediaError.MEDIA_ERR_SRC_NOT_SUPPORTED:
      return "This clip isn't available yet, or the file is unreadable.";
    default:
      return "This clip could not be played.";
  }
}

export function ClipPlayer({
  clip,
  className,
  autoPlay = false,
  onRerender,
}: ClipPlayerProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [state, setState] = useState<PlayerState>("loading");
  const [message, setMessage] = useState("");
  const [rerendering, setRerendering] = useState(false);
  // Bumping this remounts the <video>, which is the only reliable way to make a
  // browser retry a source it has already given up on.
  const [attempt, setAttempt] = useState(0);

  const isRendered = clip.render_status === "done";

  useEffect(() => {
    setState("loading");
    setMessage("");
  }, [clip.id, clip.render_status, attempt]);

  async function handleRerender() {
    if (!onRerender) return;
    setRerendering(true);
    try {
      await onRerender();
    } finally {
      setRerendering(false);
    }
  }

  if (clip.render_status === "error") {
    return (
      <Placeholder className={className} tone="error">
        <AlertTriangle className="h-8 w-8" />
        <p className="text-xs font-medium">Render failed</p>
        {clip.error_message && (
          <p className="text-[11px] text-red-300/80 max-w-[85%] text-center leading-relaxed">
            {clip.error_message}
          </p>
        )}
        {onRerender && (
          <Button
            variant="secondary"
            size="sm"
            loading={rerendering}
            onClick={handleRerender}
            className="mt-1"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Retry render
          </Button>
        )}
      </Placeholder>
    );
  }

  if (!isRendered) {
    return (
      <Placeholder className={className}>
        <Loader2 className="h-8 w-8 animate-spin" />
        <p className="text-xs">
          {clip.render_status === "rendering" ? "Rendering…" : "Queued for rendering"}
        </p>
      </Placeholder>
    );
  }

  return (
    <div className={cn("relative bg-zinc-950 overflow-hidden", className)}>
      <video
        key={attempt}
        ref={videoRef}
        src={clipsApi.streamUrl(clip.id)}
        poster={clipsApi.thumbnailUrl(clip.id)}
        className="w-full h-full object-contain"
        controls
        playsInline
        preload="metadata"
        autoPlay={autoPlay}
        onCanPlay={() => setState("ready")}
        onLoadedData={() => setState("ready")}
        onError={() => {
          setMessage(describeMediaError(videoRef.current?.error ?? null));
          setState("failed");
        }}
      />

      {state === "loading" && (
        <div className="absolute inset-0 flex items-center justify-center bg-zinc-950/60 pointer-events-none">
          <Loader2 className="h-7 w-7 animate-spin text-zinc-400" />
        </div>
      )}

      {state === "failed" && (
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-zinc-950/95 px-4 text-center">
          <AlertTriangle className="h-7 w-7 text-amber-400" />
          <p className="text-xs text-zinc-300 leading-relaxed">{message}</p>
          <div className="flex flex-wrap items-center justify-center gap-2">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setAttempt((n) => n + 1)}
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Try again
            </Button>
            {/* A reload won't fix a bad encode — offer to produce the file again. */}
            {onRerender && (
              <Button
                variant="ghost"
                size="sm"
                loading={rerendering}
                onClick={handleRerender}
              >
                Re-render
              </Button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function Placeholder({
  children,
  className,
  tone = "neutral",
}: {
  children: React.ReactNode;
  className?: string;
  tone?: "neutral" | "error";
}) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center gap-2 bg-zinc-950",
        tone === "error" ? "text-red-400" : "text-zinc-500",
        className
      )}
    >
      {children}
    </div>
  );
}
