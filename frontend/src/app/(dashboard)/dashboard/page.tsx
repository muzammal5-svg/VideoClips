"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { Header } from "@/components/layout/Header";
import { UploadZone } from "@/components/upload/UploadZone";
import { ClipOptions, type ClipConfig } from "@/components/upload/ClipOptions";
import { ProjectCard } from "@/components/project/ProjectCard";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardHeader } from "@/components/ui/Card";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { ToastContainer } from "@/components/ui/ToastContainer";
import { useProjects } from "@/hooks/useProjects";
import { useToast } from "@/hooks/useToast";
import { projectsApi } from "@/lib/api";
import { Link2, Upload, Loader2, FolderOpen } from "lucide-react";

const DEFAULT_CONFIG: ClipConfig = {
  clip_count: 5,
  min_clip_duration: 30,
  max_clip_duration: 90,
  clip_topic: "",
};

export default function DashboardPage() {
  const router = useRouter();
  const { projects, loading: projectsLoading, refetch } = useProjects();
  const { toasts, push, dismiss } = useToast();

  // Tab: "url" | "upload"
  const [tab, setTab] = useState<"url" | "upload">("url");
  const [url, setUrl] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [config, setConfig] = useState<ClipConfig>(DEFAULT_CONFIG);
  const [submitting, setSubmitting] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    // Validate before setting submitting
    if (tab === "url" && !url.trim()) { push("error", "Please enter a video URL"); return; }
    if (tab === "upload" && !file) { push("error", "Please select a video file"); return; }

    setSubmitting(true);
    try {
      let project;
      if (tab === "url") {
        project = await projectsApi.createFromUrl({ source_url: url, ...config });
      } else {
        project = await projectsApi.createFromUpload(file!, config, setUploadProgress);
      }
      push("success", "Project created — processing started!");
      await refetch();
      router.push(`/projects/${project.id}`);
    } catch (err: any) {
      push("error", err?.response?.data?.detail ?? "Failed to create project");
    } finally {
      setSubmitting(false);
      setUploadProgress(0);
    }
  }

  const inProgress = projects.filter((p) => !["done", "error"].includes(p.status));
  const done = projects.filter((p) => p.status === "done");

  return (
    <>
      <Header title="Dashboard" />
      <div className="px-6 py-8 max-w-6xl mx-auto flex flex-col gap-10">

        {/* New project form */}
        <Card>
          <CardHeader>
            <h2 className="font-semibold text-zinc-100">New Project</h2>
            <p className="text-sm text-zinc-500 mt-0.5">
              Paste a video URL or upload a file to get started
            </p>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleSubmit} className="flex flex-col gap-6">
              {/* Source tabs */}
              <div className="flex gap-1 rounded-xl bg-zinc-800/50 p-1 w-fit">
                {(["url", "upload"] as const).map((t) => (
                  <button
                    key={t}
                    type="button"
                    onClick={() => setTab(t)}
                    className={`flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-colors ${
                      tab === t
                        ? "bg-zinc-700 text-zinc-100 shadow-sm"
                        : "text-zinc-500 hover:text-zinc-300"
                    }`}
                  >
                    {t === "url" ? <Link2 className="h-3.5 w-3.5" /> : <Upload className="h-3.5 w-3.5" />}
                    {t === "url" ? "Video URL" : "Upload File"}
                  </button>
                ))}
              </div>

              {tab === "url" ? (
                <div className="flex flex-col gap-2">
                  <label className="text-sm font-medium text-zinc-300">
                    YouTube / Vimeo / direct MP4 URL
                  </label>
                  <input
                    type="url"
                    value={url}
                    onChange={(e) => setUrl(e.target.value)}
                    placeholder="https://youtube.com/watch?v=..."
                    disabled={submitting}
                    className="rounded-xl border border-zinc-700 bg-zinc-900 px-4 py-3 text-sm text-zinc-100 placeholder:text-zinc-600 focus:outline-none focus:ring-2 focus:ring-brand-500"
                  />
                </div>
              ) : (
                <div className="flex flex-col gap-3">
                  <UploadZone onFile={setFile} disabled={submitting} />
                  {file && (
                    <p className="text-sm text-zinc-400 flex items-center gap-2">
                      <span className="truncate">{file.name}</span>
                      <span className="text-zinc-600 shrink-0">
                        ({(file.size / 1024 / 1024).toFixed(1)} MB)
                      </span>
                    </p>
                  )}
                  {submitting && uploadProgress > 0 && uploadProgress < 100 && (
                    <div className="flex flex-col gap-1">
                      <p className="text-xs text-zinc-500">Uploading…</p>
                      <ProgressBar value={uploadProgress} showLabel />
                    </div>
                  )}
                </div>
              )}

              {/* Options */}
              <div className="rounded-xl border border-zinc-800 bg-zinc-900/40 p-4">
                <p className="text-sm font-medium text-zinc-300 mb-4">Clip settings</p>
                <ClipOptions value={config} onChange={setConfig} disabled={submitting} />
              </div>

              <Button
                type="submit"
                size="lg"
                loading={submitting}
                disabled={submitting || (tab === "url" ? !url.trim() : !file)}
                className="self-start"
              >
                {submitting ? "Processing…" : "Generate Clips"}
              </Button>
            </form>
          </CardContent>
        </Card>

        {/* In-progress */}
        {inProgress.length > 0 && (
          <section>
            <h2 className="text-base font-semibold text-zinc-100 mb-4 flex items-center gap-2">
              <Loader2 className="h-4 w-4 animate-spin text-brand-400" />
              Processing ({inProgress.length})
            </h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              {inProgress.map((p) => <ProjectCard key={p.id} project={p} />)}
            </div>
          </section>
        )}

        {/* Completed projects */}
        <section>
          <h2 className="text-base font-semibold text-zinc-100 mb-4 flex items-center gap-2">
            <FolderOpen className="h-4 w-4 text-zinc-400" />
            Your Projects
            {done.length > 0 && (
              <span className="text-xs text-zinc-600 font-normal">({done.length} ready)</span>
            )}
          </h2>

          {projectsLoading ? (
            <div className="flex items-center gap-2 text-zinc-500 text-sm">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading…
            </div>
          ) : done.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-zinc-800 py-16 flex flex-col items-center gap-3 text-zinc-600">
              <FolderOpen className="h-10 w-10" />
              <p className="text-sm">No completed projects yet. Create your first one above!</p>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              {done.map((p) => <ProjectCard key={p.id} project={p} />)}
            </div>
          )}
        </section>
      </div>

      <ToastContainer toasts={toasts} onDismiss={dismiss} />
    </>
  );
}
