"use client";
import { useState, useEffect, useCallback } from "react";
import { projectsApi } from "@/lib/api";
import type { Project, ProjectDetail } from "@/types";

export function useProjects() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setLoading(true);
      const data = await projectsApi.list();
      setProjects(data);
    } catch (e: any) {
      setError(e?.response?.data?.detail ?? "Failed to load projects");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  return { projects, loading, error, refetch: load };
}

export function useProject(id: string) {
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (showLoading = false) => {
    if (!id) return;
    if (showLoading) setLoading(true);
    try {
      const data = await projectsApi.get(id);
      setProject(data);
      setError(null);
    } catch (e: any) {
      setError(e?.response?.data?.detail ?? "Failed to load project");
    } finally {
      setLoading(false);
    }
  }, [id]);

  // Initial load
  useEffect(() => { load(true); }, [load]);

  // Auto-poll while processing (silent, no loading spinner)
  useEffect(() => {
    if (!project) return;
    if (["done", "error"].includes(project.status)) return;

    const interval = setInterval(() => load(false), 3000);
    return () => clearInterval(interval);
  }, [project?.status, load]);

  return { project, loading, error, refetch: () => load(true) };
}
