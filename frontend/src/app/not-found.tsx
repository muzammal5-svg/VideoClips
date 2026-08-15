import Link from "next/link";
import { Button } from "@/components/ui/Button";
import { Scissors } from "lucide-react";

export default function NotFound() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-6 bg-zinc-950 px-4 text-center">
      <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-zinc-900 border border-zinc-800">
        <Scissors className="h-7 w-7 text-zinc-500" />
      </div>
      <div>
        <h1 className="text-4xl font-bold text-white">404</h1>
        <p className="mt-2 text-zinc-400">This page doesn&apos;t exist.</p>
      </div>
      <Link href="/dashboard">
        <Button>Back to Dashboard</Button>
      </Link>
    </div>
  );
}
