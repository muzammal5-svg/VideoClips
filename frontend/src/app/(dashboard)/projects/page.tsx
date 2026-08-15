"use client";
import { Header } from "@/components/layout/Header";
import { ProjectCard } from "@/components/project/ProjectCard";
import { useProjects } from "@/hooks/useProjects";
import { Loader2, FolderOpen } from "lucide-react";

export default function ProjectsPage() {
  const { projects, loading } = useProjects();

  return (
    <>
      <Header title="All Projects" />
      <div className="px-6 py-8 max-w-6xl mx-auto">
        {loading ? (
          <div className="flex items-center gap-2 text-zinc-500 text-sm">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading projects…
          </div>
        ) : projects.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-zinc-800 py-24 flex flex-col items-center gap-3 text-zinc-600">
            <FolderOpen className="h-12 w-12" />
            <p className="text-sm">You haven&apos;t created any projects yet.</p>
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
            {projects.map((p) => (
              <ProjectCard key={p.id} project={p} />
            ))}
          </div>
        )}
      </div>
    </>
  );
}
