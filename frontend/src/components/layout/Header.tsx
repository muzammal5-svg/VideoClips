"use client";
import Link from "next/link";
import { useAuthStore } from "@/store/auth";
import { Button } from "@/components/ui/Button";
import { Plus } from "lucide-react";

export function Header({ title }: { title?: string }) {
  const { user } = useAuthStore();

  return (
    <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-zinc-800 bg-zinc-950/80 backdrop-blur-sm px-6">
      <h1 className="text-base font-semibold text-zinc-100">{title}</h1>
      <div className="flex items-center gap-3">
        <Link href="/dashboard">
          <Button size="sm" className="gap-1.5">
            <Plus className="h-3.5 w-3.5" />
            New Project
          </Button>
        </Link>
      </div>
    </header>
  );
}
