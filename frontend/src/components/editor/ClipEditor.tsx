"use client";
import { useEffect, useState } from "react";
import { clipsApi } from "@/lib/api";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardHeader } from "@/components/ui/Card";
import { ClipPlayer } from "@/components/clip/ClipPlayer";
import { cn, formatDuration, aspectRatioLabel, viralityColor } from "@/lib/utils";
import { Download, Save, Zap, RefreshCw } from "lucide-react";
import type {
  Clip,
  AspectRatio,
  CaptionStyle,
  CaptionStyleOption,
  ReframeMode,
} from "@/types";

const ASPECT_RATIOS: AspectRatio[] = ["9:16", "1:1", "16:9", "4:5"];

/**
 * How to fill the frame when the output shape differs from the source.
 * These match `reframe_mode` on the backend renderer.
 */
const REFRAME_MODES: { value: ReframeMode; label: string; hint: string }[] = [
  { value: "crop", label: "Crop", hint: "Fills the frame; edges are cut off" },
  { value: "blur", label: "Blur bars", hint: "Whole frame kept, blurred backdrop" },
  { value: "fit", label: "Letterbox", hint: "Whole frame kept, black bars" },
];

/** Shown only if /clips/styles is unreachable, so the editor still works offline. */
const FALLBACK_STYLES: CaptionStyleOption[] = [
  { value: "default", label: "Bold White", uppercase: false, karaoke: true },
  { value: "minimal", label: "Minimal", uppercase: false, karaoke: false },
  { value: "bold_yellow", label: "Bold Yellow", uppercase: true, karaoke: true },
  { value: "subtitle", label: "Subtitle", uppercase: false, karaoke: false },
  { value: "hormozi", label: "Hype (Green Pop)", uppercase: true, karaoke: true },
  { value: "podcast", label: "Podcast (Clean Box)", uppercase: false, karaoke: true },
];

interface ClipEditorProps {
  clip: Clip;
  onSave: (updated: Clip) => void;
  onToast: (type: "success" | "error", msg: string) => void;
}

export function ClipEditor({ clip, onSave, onToast }: ClipEditorProps) {
  const [saving, setSaving] = useState(false);
  const [rerendering, setRerendering] = useState(false);
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>(clip.aspect_ratio);
  const [captionStyle, setCaptionStyle] = useState<CaptionStyle>(clip.caption_style);
  const [reframeMode, setReframeMode] = useState<ReframeMode>(
    clip.reframe_mode ?? "crop"
  );
  const [burnCaptions, setBurnCaptions] = useState<boolean>(clip.burn_captions ?? true);
  const [hookText, setHookText] = useState(clip.hook_text ?? "");
  const [caption, setCaption] = useState(clip.suggested_caption ?? "");
  const [hashtags, setHashtags] = useState((clip.hashtags ?? []).join(" "));
  const [startTime, setStartTime] = useState(clip.start_time);
  const [endTime, setEndTime] = useState(clip.end_time);
  const [captionStyles, setCaptionStyles] = useState<CaptionStyleOption[] | null>(null);

  // Presets come from the API so the editor always matches the renderer —
  // a hardcoded list would drift the moment a style is added on the backend.
  useEffect(() => {
    clipsApi
      .styles()
      .then(setCaptionStyles)
      .catch(() => setCaptionStyles(null));
  }, []);

  const isDirty =
    aspectRatio !== clip.aspect_ratio ||
    captionStyle !== clip.caption_style ||
    reframeMode !== (clip.reframe_mode ?? "crop") ||
    burnCaptions !== (clip.burn_captions ?? true) ||
    hookText !== (clip.hook_text ?? "") ||
    caption !== (clip.suggested_caption ?? "") ||
    hashtags !== (clip.hashtags ?? []).join(" ") ||
    startTime !== clip.start_time ||
    endTime !== clip.end_time;

  async function handleSave() {
    setSaving(true);
    try {
      const updated = await clipsApi.update(clip.id, {
        aspect_ratio: aspectRatio,
        caption_style: captionStyle,
        reframe_mode: reframeMode,
        burn_captions: burnCaptions,
        hook_text: hookText.trim() || null,
        suggested_caption: caption,
        hashtags: hashtags.split(/\s+/).filter(Boolean),
        start_time: startTime,
        end_time: endTime,
      });
      onSave(updated);
      onToast("success", "Changes saved — re-rendering clip…");
    } catch {
      onToast("error", "Failed to save changes");
    } finally {
      setSaving(false);
    }
  }

  /** Retry after a failed render — the clip's settings are unchanged, so `update` would no-op. */
  async function handleRerender() {
    setRerendering(true);
    try {
      const updated = await clipsApi.rerender(clip.id);
      onSave(updated);
      onToast("success", "Render re-queued");
    } catch {
      onToast("error", "Failed to re-queue render");
    } finally {
      setRerendering(false);
    }
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
      {/* Left — Preview */}
      <div className="flex flex-col gap-4">
        <Card>
          <CardHeader>
            <h2 className="text-sm font-semibold text-zinc-100">Preview</h2>
          </CardHeader>
          <CardContent className="flex flex-col items-center gap-4">
            <ClipPlayer
              clip={clip}
              onRerender={handleRerender}
              className={cn(
                "rounded-xl",
                aspectRatio === "9:16" ? "w-56 aspect-[9/16]" :
                aspectRatio === "1:1" ? "w-72 aspect-square" :
                "w-full aspect-video"
              )}
            />

            {/* Metadata */}
            <div className="flex items-center gap-4 text-sm w-full">
              <div className="flex items-center gap-1.5">
                <Zap className="h-4 w-4 text-amber-400" />
                <span className={cn("font-bold", viralityColor(clip.virality_score))}>
                  {clip.virality_score}
                </span>
                <span className="text-zinc-500">virality</span>
              </div>
              <div className="text-zinc-500">
                {formatDuration(startTime)} → {formatDuration(endTime)}
                <span className="ml-2 text-zinc-600">({formatDuration(endTime - startTime)})</span>
              </div>
            </div>

            {/* Download */}
            {clip.render_status === "done" && (
              <div className="flex gap-2 w-full">
                <a href={clipsApi.downloadUrl(clip.id)} download className="flex-1">
                  <Button variant="secondary" size="sm" className="w-full">
                    <Download className="h-3.5 w-3.5" />
                    Download MP4
                  </Button>
                </a>
                <Button
                  variant="ghost"
                  size="sm"
                  loading={rerendering}
                  onClick={handleRerender}
                  title="Produce this file again with the current settings"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Re-render
                </Button>
              </div>
            )}
          </CardContent>
        </Card>

        {/* Transcript */}
        {clip.transcript_segment && (
          <Card>
            <CardHeader>
              <h2 className="text-sm font-semibold text-zinc-100">Transcript</h2>
            </CardHeader>
            <CardContent>
              <p className="text-sm text-zinc-400 leading-relaxed">{clip.transcript_segment}</p>
            </CardContent>
          </Card>
        )}
      </div>

      {/* Right — Controls */}
      <div className="flex flex-col gap-4">
        {/* Timing */}
        <Card>
          <CardHeader>
            <h2 className="text-sm font-semibold text-zinc-100">Timing</h2>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            <div className="grid grid-cols-2 gap-3">
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-zinc-400">Start time (s)</label>
                <input
                  type="number"
                  value={startTime}
                  step={0.1}
                  min={0}
                  onChange={(e) => setStartTime(Number(e.target.value))}
                  className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:ring-2 focus:ring-brand-500"
                />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-zinc-400">End time (s)</label>
                <input
                  type="number"
                  value={endTime}
                  step={0.1}
                  min={startTime + 1}
                  onChange={(e) => setEndTime(Number(e.target.value))}
                  className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:ring-2 focus:ring-brand-500"
                />
              </div>
            </div>
            <p className="text-xs text-zinc-500">
              Duration: <span className="text-zinc-300">{formatDuration(endTime - startTime)}</span>
            </p>
          </CardContent>
        </Card>

        {/* Aspect ratio */}
        <Card>
          <CardHeader>
            <h2 className="text-sm font-semibold text-zinc-100">Aspect Ratio</h2>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-2 gap-2">
              {ASPECT_RATIOS.map((ar) => (
                <button
                  key={ar}
                  onClick={() => setAspectRatio(ar)}
                  className={cn(
                    "flex flex-col items-center justify-center gap-1 rounded-xl border py-3 px-2 text-xs font-medium transition-all",
                    aspectRatio === ar
                      ? "border-brand-500 bg-brand-600/10 text-brand-300"
                      : "border-zinc-700 text-zinc-400 hover:border-zinc-500 hover:text-zinc-200"
                  )}
                >
                  <AspectIcon ratio={ar} />
                  <span>{ar}</span>
                  <span className="text-zinc-600 font-normal">{aspectRatioLabel(ar)}</span>
                </button>
              ))}
            </div>
          </CardContent>
        </Card>

        {/* Reframe mode */}
        <Card>
          <CardHeader>
            <h2 className="text-sm font-semibold text-zinc-100">Reframe Mode</h2>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-3 gap-2">
              {REFRAME_MODES.map(({ value, label, hint }) => (
                <button
                  key={value}
                  onClick={() => setReframeMode(value)}
                  className={cn(
                    "flex flex-col items-center justify-center gap-1 rounded-xl border py-3 px-2 text-xs font-medium transition-all",
                    reframeMode === value
                      ? "border-brand-500 bg-brand-600/10 text-brand-300"
                      : "border-zinc-700 text-zinc-400 hover:border-zinc-500 hover:text-zinc-200"
                  )}
                >
                  <span>{label}</span>
                  <span className="text-zinc-600 font-normal leading-tight text-center">
                    {hint}
                  </span>
                </button>
              ))}
            </div>
            <p className="text-xs text-zinc-500 mt-2">
              How the source fills the frame when the output shape is different.
            </p>
          </CardContent>
        </Card>

        {/* Caption style */}
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-zinc-100">Caption Style</h2>
              <label className="flex items-center gap-1.5 text-xs text-zinc-400 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={burnCaptions}
                  onChange={(e) => setBurnCaptions(e.target.checked)}
                  className="h-3.5 w-3.5 rounded border-zinc-600 bg-zinc-800 accent-brand-500"
                />
                Burned in
              </label>
            </div>
          </CardHeader>
          <CardContent>
            <div
              className={cn(
                "flex flex-col gap-2 transition-opacity",
                !burnCaptions && "opacity-40 pointer-events-none"
              )}
              aria-disabled={!burnCaptions}
            >
              {(captionStyles ?? FALLBACK_STYLES).map(({ value, label, karaoke }) => (
                <button
                  key={value}
                  onClick={() => setCaptionStyle(value)}
                  className={cn(
                    "flex items-center gap-3 rounded-lg border px-3 py-2.5 text-sm text-left transition-all",
                    captionStyle === value
                      ? "border-brand-500 bg-brand-600/10 text-brand-300"
                      : "border-zinc-700 text-zinc-400 hover:border-zinc-500 hover:text-zinc-200"
                  )}
                >
                  <div className={cn(
                    "h-4 w-4 rounded-full border-2 shrink-0",
                    captionStyle === value ? "border-brand-400 bg-brand-500" : "border-zinc-600"
                  )} />
                  <span className="flex-1">{label}</span>
                  {karaoke && (
                    <span className="text-[10px] uppercase tracking-wide text-zinc-500">
                      word-by-word
                    </span>
                  )}
                </button>
              ))}
            </div>
          </CardContent>
        </Card>

        {/* Social copy */}
        <Card>
          <CardHeader>
            <h2 className="text-sm font-semibold text-zinc-100">Social Copy</h2>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-zinc-400">
                Hook <span className="text-zinc-600">— burned across the top of the video</span>
              </label>
              <input
                type="text"
                value={hookText}
                onChange={(e) => setHookText(e.target.value)}
                maxLength={80}
                placeholder="The first 3 seconds decide everything"
                className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:ring-2 focus:ring-brand-500"
              />
            </div>
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-zinc-400">Caption</label>
              <textarea
                value={caption}
                onChange={(e) => setCaption(e.target.value)}
                rows={3}
                maxLength={150}
                className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-sm text-zinc-100 resize-none focus:outline-none focus:ring-2 focus:ring-brand-500"
              />
              <p className="text-xs text-zinc-600 text-right">{caption.length}/150</p>
            </div>
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-zinc-400">Hashtags</label>
              <input
                type="text"
                value={hashtags}
                onChange={(e) => setHashtags(e.target.value)}
                placeholder="#viral #shorts #trending"
                className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:ring-2 focus:ring-brand-500"
              />
            </div>
          </CardContent>
        </Card>

        {/* Save */}
        <Button
          onClick={handleSave}
          loading={saving}
          disabled={!isDirty || saving}
          size="lg"
          className="w-full"
        >
          <Save className="h-4 w-4" />
          Save & Re-render
        </Button>
      </div>
    </div>
  );
}

function AspectIcon({ ratio }: { ratio: AspectRatio }) {
  const dims: Record<AspectRatio, { w: number; h: number }> = {
    "9:16": { w: 9, h: 16 },
    "1:1": { w: 12, h: 12 },
    "16:9": { w: 16, h: 9 },
    "4:5": { w: 10, h: 12 },
  };
  const d = dims[ratio];
  const scale = 16;
  const w = (d.w / Math.max(d.w, d.h)) * scale;
  const h = (d.h / Math.max(d.w, d.h)) * scale;

  return (
    <div
      className="border-2 border-current rounded-sm"
      style={{ width: w, height: h }}
      aria-hidden="true"
    />
  );
}
