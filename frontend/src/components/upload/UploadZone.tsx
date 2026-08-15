"use client";
import { useCallback, useState } from "react";
import { useDropzone } from "react-dropzone";
import { cn } from "@/lib/utils";
import { UploadCloud, Film } from "lucide-react";

interface UploadZoneProps {
  onFile: (file: File) => void;
  disabled?: boolean;
}

const ACCEPTED = {
  "video/mp4": [".mp4"],
  "video/quicktime": [".mov"],
  "video/x-matroska": [".mkv"],
  "video/webm": [".webm"],
};

export function UploadZone({ onFile, disabled }: UploadZoneProps) {
  const [dragActive, setDragActive] = useState(false);

  const onDrop = useCallback(
    (accepted: File[]) => {
      if (accepted[0]) onFile(accepted[0]);
    },
    [onFile]
  );

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: ACCEPTED,
    maxFiles: 1,
    disabled,
    onDragEnter: () => setDragActive(true),
    onDragLeave: () => setDragActive(false),
  });

  return (
    <div
      {...getRootProps()}
      className={cn(
        "relative flex flex-col items-center justify-center gap-4",
        "rounded-2xl border-2 border-dashed p-12 cursor-pointer transition-all",
        "focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500",
        isDragActive
          ? "border-brand-500 bg-brand-500/5"
          : "border-zinc-700 hover:border-zinc-500 bg-zinc-900/40",
        disabled && "opacity-50 cursor-not-allowed"
      )}
    >
      <input {...getInputProps()} />

      <div className={cn(
        "flex h-16 w-16 items-center justify-center rounded-2xl transition-colors",
        isDragActive ? "bg-brand-600/20" : "bg-zinc-800"
      )}>
        {isDragActive
          ? <UploadCloud className="h-8 w-8 text-brand-400 animate-bounce" />
          : <Film className="h-8 w-8 text-zinc-400" />
        }
      </div>

      <div className="text-center">
        <p className="font-medium text-zinc-200">
          {isDragActive ? "Drop it here!" : "Drop your video here"}
        </p>
        <p className="mt-1 text-sm text-zinc-500">
          or <span className="text-brand-400 hover:underline">browse files</span>
        </p>
        <p className="mt-3 text-xs text-zinc-600">
          MP4, MOV, MKV, WebM · up to several GB
        </p>
      </div>
    </div>
  );
}
