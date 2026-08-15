"use client";
import { use, useState } from "react";
import Link from "next/link";
import { useProject } from "@/hooks/useProjects";
import { useToast } from "@/hooks/useToast";
import { Header } from "@/components/layout/Header";
import { ProcessingStatus } from "@/components/project/ProcessingStatus";
import { ClipCard } from "@/components/clip/ClipCard";
import { ToastContainer } from "@/components/ui/ToastContainer";
import { Button } from "@/components/ui/Button";
import { projectsApi } from "@/lib/api";
import { formatDuration, formatRelativeTime } from "@/lib/utils";
import {
  ArrowLeft, Clock, Globe, Loader2, Scissors, Download, Trash2, RefreshCw
} from "lucide-react";
import { useRouter } from "next/navigation";

export default function ProjectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  const { project, loading, refetch } = useProject(id);
  const { toasts, push, dismiss } = useToast();
  const [deleting, setDeleting] = useState(false);
  const [retrying, setRetrying] = useState(false);

  async function handleDelete() {
    if (!confirm("Delete this project and all its clips? This cannot be undone.")) return;
    setDeleting(true);
    try {
      await projectsApi.delete(id);
      router.push("/dashboard");
    } catch {
      push("error", "Failed to delete project");
      setDeleting(false);
    }
  }

  /**
   * Re-run the pipeline from the start. Worth offering because most failures are
   * transient — a throttled download, a timed-out API call.
   */
  async function handleRetry() {
    setRetrying(true);
    try {
      await projectsApi.retry(id);
      push("success", "Processing restarted");
      await refetch();
    } catch {
      push("error", "Could not restart processing");
    } finally {
      setRetrying(false);
    }
  }

  if (loading) {
    return (
      <div className="flex h-screen items-center justify-center">
        <Loader2 className="h-6 w-6 animate-spin text-zinc-500" />
      </div>
    );
  }

  if (!project) {
    return (
      <div className="flex h-screen flex-col items-center justify-center gap-4 text-zinc-500">
        <p>Project not found.</p>
        <Link href="/dashboard"><Button variant="secondary">Back to dashboard</Button></Link>
      </div>
    );
  }

  const isProcessing = !["done", "error"].includes(project.status);
  const readyClips = project.clips?.filter((c) => c.render_status === "done") ?? [];

  return (
    <>
      <Header title="Project" />
      <div className="px-6 py-8 max-w-6xl mx-auto flex flex-col gap-8">

        {/* Back + title */}
        <div className="flex items-start gap-4">
          <Link href="/dashboard">
            <Button variant="ghost" size="sm" className="gap-1.5 -ml-1">
              <ArrowLeft className="h-4 w-4" />
              Back
            </Button>
          </Link>
          <div className="flex-1 min-w-0">
            <h1 className="text-2xl font-bold text-white truncate">
              {project.title ?? project.source_filename ?? "Untitled Video"}
            </h1>
            <div className="flex flex-wrap items-center gap-3 mt-2 text-xs text-zinc-500">
              {project.duration_seconds && (
                <span className="flex items-center gap-1">
                  <Clock className="h-3 w-3" />
                  {formatDuration(project.duration_seconds)}
                </span>
              )}
              {project.language && (
                <span className="flex items-center gap-1">
                  <Globe className="h-3 w-3" />
                  {project.language.toUpperCase()}
                </span>
              )}
              <span className="flex items-center gap-1">
                <Scissors className="h-3 w-3" />
                {project.clip_count} clips requested
              </span>
              <span>{formatRelativeTime(project.created_at)}</span>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {readyClips.length > 0 && (
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  window.location.href = projectsApi.downloadAllUrl(project.id);
                }}
              >
                <Download className="h-3.5 w-3.5" />
                Download all ({readyClips.length})
              </Button>
            )}
            <Button
              variant="danger"
              size="sm"
              loading={deleting}
              onClick={handleDelete}
            >
              <Trash2 className="h-3.5 w-3.5" />
              Delete
            </Button>
          </div>
        </div>

        {/* Processing status */}
        {isProcessing && (
          <ProcessingStatus
            status={project.status}
            progress={project.progress}
            errorMessage={project.error_message}
          />
        )}

        {project.status === "error" && (
          <div className="rounded-2xl border border-red-800 bg-red-900/20 px-6 py-5 flex flex-wrap items-center gap-4">
            <div className="flex-1 min-w-[16rem]">
              <p className="font-semibold text-red-300 mb-1">Processing failed</p>
              <p className="text-sm text-red-400">{project.error_message}</p>
            </div>
            <Button variant="secondary" size="sm" loading={retrying} onClick={handleRetry}>
              <RefreshCw className="h-3.5 w-3.5" />
              Retry
            </Button>
          </div>
        )}

        {/* Clips grid */}
        {project.clips && project.clips.length > 0 && (
          <section>
            <div className="flex items-center justify-between mb-5">
              <h2 className="text-lg font-semibold text-zinc-100">
                Generated Clips
                <span className="ml-2 text-sm font-normal text-zinc-500">
                  ({project.clips.length})
                </span>
              </h2>
              {isProcessing && (
                <span className="flex items-center gap-1.5 text-xs text-zinc-500">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Rendering…
                </span>
              )}
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-4">
              {project.clips
                .slice()
                .sort((a, b) => b.virality_score - a.virality_score)
                .map((clip) => (
                  <ClipCard key={clip.id} clip={clip} projectId={id} />
                ))}
            </div>
          </section>
        )}

        {/* Transcript preview */}
        {project.transcript_json && (
          <section>
            <h2 className="text-base font-semibold text-zinc-100 mb-3">Transcript</h2>
            <div className="rounded-2xl border border-zinc-800 bg-zinc-900/40 p-5 max-h-64 overflow-y-auto">
              <p className="text-sm text-zinc-400 leading-relaxed whitespace-pre-wrap">
                {project.transcript_json.full_text}
              </p>
            </div>
          </section>
        )}
      </div>

      <ToastContainer toasts={toasts} onDismiss={dismiss} />
    </>
  );
}
