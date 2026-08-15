"use client";
import { cn, statusColor, statusLabel } from "@/lib/utils";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { Card, CardContent } from "@/components/ui/Card";
import {
  Download, Mic, Brain, Scissors, CheckCircle2, XCircle, Loader2
} from "lucide-react";
import type { ProjectStatus } from "@/types";

const STEPS: { status: ProjectStatus; label: string; icon: React.ElementType }[] = [
  { status: "downloading", label: "Downloading video", icon: Download },
  { status: "transcribing", label: "Transcribing audio", icon: Mic },
  { status: "analyzing", label: "AI analysis", icon: Brain },
  { status: "clipping", label: "Rendering clips", icon: Scissors },
];

const STATUS_ORDER: ProjectStatus[] = [
  "pending", "downloading", "transcribing", "analyzing", "clipping", "done", "error"
];

interface ProcessingStatusProps {
  status: ProjectStatus;
  progress: number;
  errorMessage?: string | null;
}

export function ProcessingStatus({ status, progress, errorMessage }: ProcessingStatusProps) {
  const currentIdx = STATUS_ORDER.indexOf(status);

  return (
    <Card>
      <CardContent className="flex flex-col gap-6 py-6">
        <div className="flex flex-col gap-1">
          <div className="flex items-center justify-between">
            <p className={cn("text-sm font-semibold", statusColor(status))}>
              {statusLabel(status)}
            </p>
            <span className="text-sm text-zinc-500">{progress}%</span>
          </div>
          <ProgressBar value={progress} />
        </div>

        <div className="flex flex-col gap-3">
          {STEPS.map(({ status: stepStatus, label, icon: Icon }) => {
            const stepIdx = STATUS_ORDER.indexOf(stepStatus);
            const isDone = currentIdx > stepIdx && status !== "error";
            const isActive = status === stepStatus;
            // Error: highlight the last completed step as errored
            const isErrored = status === "error" && currentIdx === stepIdx;
            const isPending = currentIdx < stepIdx && !isActive;

            return (
              <div key={stepStatus} className="flex items-center gap-3">
                <div className={cn(
                  "flex h-8 w-8 items-center justify-center rounded-full border transition-colors shrink-0",
                  isDone && "border-emerald-600 bg-emerald-900/30",
                  isActive && "border-brand-500 bg-brand-900/30 animate-pulse",
                  isPending && "border-zinc-700 bg-zinc-800/40",
                  isErrored && "border-red-600 bg-red-900/30",
                )}>
                  {isDone && <CheckCircle2 className="h-4 w-4 text-emerald-400" />}
                  {isActive && <Loader2 className="h-4 w-4 text-brand-400 animate-spin" />}
                  {isPending && <Icon className="h-4 w-4 text-zinc-600" />}
                  {isErrored && <XCircle className="h-4 w-4 text-red-400" />}
                </div>
                <span className={cn(
                  "text-sm",
                  isDone && "text-zinc-300",
                  isActive && "text-zinc-100 font-medium",
                  isPending && "text-zinc-600",
                  isErrored && "text-red-300 font-medium",
                )}>
                  {label}
                </span>
              </div>
            );
          })}
        </div>

        {status === "error" && errorMessage && (
          <p className="rounded-lg border border-red-800 bg-red-900/20 px-4 py-3 text-sm text-red-300">
            {errorMessage}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
