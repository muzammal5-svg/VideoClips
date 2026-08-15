"use client";
import { use, useState, useEffect } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { clipsApi } from "@/lib/api";
import { ClipEditor } from "@/components/editor/ClipEditor";
import { Header } from "@/components/layout/Header";
import { Button } from "@/components/ui/Button";
import { ToastContainer } from "@/components/ui/ToastContainer";
import { useToast } from "@/hooks/useToast";
import { ArrowLeft, Loader2 } from "lucide-react";
import type { Clip } from "@/types";

export default function ClipEditorPage({
  params,
}: {
  params: Promise<{ id: string; clipId: string }>;
}) {
  const { id: projectId, clipId } = use(params);
  const { toasts, push, dismiss } = useToast();
  const [clip, setClip] = useState<Clip | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    clipsApi
      .get(clipId)
      .then(setClip)
      .catch(() => push("error", "Failed to load clip"))
      .finally(() => setLoading(false));
  }, [clipId]);

  // Poll while rendering
  useEffect(() => {
    if (!clip) return;
    if (clip.render_status !== "rendering" && clip.render_status !== "pending") return;
    const timer = setInterval(async () => {
      try {
        const updated = await clipsApi.get(clipId);
        setClip(updated);
        if (updated.render_status === "done") {
          push("success", "Clip re-rendered successfully!");
        }
      } catch {}
    }, 3000);
    return () => clearInterval(timer);
  }, [clip?.render_status]);

  if (loading) {
    return (
      <div className="flex h-screen items-center justify-center">
        <Loader2 className="h-6 w-6 animate-spin text-zinc-500" />
      </div>
    );
  }

  if (!clip) {
    return (
      <div className="flex h-screen flex-col items-center justify-center gap-4 text-zinc-500">
        <p>Clip not found.</p>
        <Link href={`/projects/${projectId}`}>
          <Button variant="secondary">Back to project</Button>
        </Link>
      </div>
    );
  }

  return (
    <>
      <Header title={`Edit Clip ${clip.index + 1}`} />
      <div className="px-6 py-8 max-w-6xl mx-auto flex flex-col gap-6">
        <Link href={`/projects/${projectId}`}>
          <Button variant="ghost" size="sm" className="gap-1.5 -ml-1">
            <ArrowLeft className="h-4 w-4" />
            Back to project
          </Button>
        </Link>

        <div>
          <h1 className="text-2xl font-bold text-white">
            Clip {clip.index + 1}
          </h1>
          <p className="text-sm text-zinc-500 mt-1">
            Adjust timing, aspect ratio, caption style, and social copy
          </p>
        </div>

        <ClipEditor
          clip={clip}
          onSave={(updated) => setClip(updated)}
          onToast={push}
        />
      </div>

      <ToastContainer toasts={toasts} onDismiss={dismiss} />
    </>
  );
}
