export interface User {
  id: string;
  email: string;
  full_name: string | null;
  avatar_url: string | null;
  plan: "free" | "pro" | "team";
  minutes_used: number;
  created_at: string;
}

export interface Project {
  id: string;
  title: string | null;
  source_url: string | null;
  source_filename: string | null;
  duration_seconds: number | null;
  language: string | null;
  status: ProjectStatus;
  progress: number;
  error_message: string | null;
  clip_count: number;
  created_at: string;
  updated_at: string;
}

export type ProjectStatus =
  | "pending"
  | "downloading"
  | "transcribing"
  | "analyzing"
  | "clipping"
  | "done"
  | "error";

export interface ProjectDetail extends Project {
  transcript_json: TranscriptData | null;
  clips: Clip[];
}

export interface TranscriptData {
  language: string;
  full_text: string;
  segments: TranscriptSegment[];
}

export interface TranscriptSegment {
  id: number;
  start: number;
  end: number;
  text: string;
  words: TranscriptWord[];
}

export interface TranscriptWord {
  word: string;
  start: number;
  end: number;
  probability: number;
}

export interface Clip {
  id: string;
  project_id: string;
  index: number;
  start_time: number;
  end_time: number;
  duration: number;
  virality_score: number;
  reason: string | null;
  suggested_caption: string | null;
  hashtags: string[] | null;
  transcript_segment: string | null;
  aspect_ratio: AspectRatio;
  output_path: string | null;
  thumbnail_path: string | null;
  caption_style: CaptionStyle;
  render_status: RenderStatus;
  is_published: boolean;
  hook_text: string | null;
  reframe_mode: ReframeMode | null;
  burn_captions: boolean | null;
  /** Why a render failed — only set when render_status is "error". */
  error_message: string | null;
}

export type AspectRatio = "9:16" | "1:1" | "16:9" | "4:5";
export type CaptionStyle =
  | "default"
  | "minimal"
  | "bold_yellow"
  | "subtitle"
  | "hormozi"
  | "podcast";
export type ReframeMode = "crop" | "blur" | "fit";
export type RenderStatus = "pending" | "rendering" | "done" | "error";

/** One caption preset as returned by GET /api/clips/styles. */
export interface CaptionStyleOption {
  value: CaptionStyle;
  label: string;
  uppercase: boolean;
  karaoke: boolean;
}

export interface AuthToken {
  access_token: string;
  token_type: string;
  user: User;
}
