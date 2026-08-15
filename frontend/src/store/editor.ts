import { create } from "zustand";
import type { Clip, AspectRatio, CaptionStyle } from "@/types";

interface EditorState {
  selectedClip: Clip | null;
  isPlaying: boolean;
  currentTime: number;
  pendingChanges: Partial<Clip>;
  isDirty: boolean;

  setSelectedClip: (clip: Clip | null) => void;
  setIsPlaying: (v: boolean) => void;
  setCurrentTime: (t: number) => void;
  updatePending: (changes: Partial<Clip>) => void;
  clearPending: () => void;
}

export const useEditorStore = create<EditorState>((set) => ({
  selectedClip: null,
  isPlaying: false,
  currentTime: 0,
  pendingChanges: {},
  isDirty: false,

  setSelectedClip: (clip) => set({ selectedClip: clip, pendingChanges: {}, isDirty: false }),
  setIsPlaying: (v) => set({ isPlaying: v }),
  setCurrentTime: (t) => set({ currentTime: t }),
  updatePending: (changes) =>
    set((s) => ({
      pendingChanges: { ...s.pendingChanges, ...changes },
      isDirty: true,
    })),
  clearPending: () => set({ pendingChanges: {}, isDirty: false }),
}));
