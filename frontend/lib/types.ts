export type Mode = "video" | "audio";

export interface FormatOption {
  format_token: string;
  label: string;
  language: string | null;
  note: string | null;
  default: boolean;
  streamable: boolean;
  output: "original" | "compatible" | "mp3" | "opus" | "m4a";
  container: string;
  width: number | null;
  height: number | null;
  fps: number | null;
  video_codec: string | null;
  audio_codec: string | null;
  dynamic_range: string | null;
  bitrate: number | null;
  file_size: number | null;
  estimated_file_size: number | null;
  combination: "separate" | "combined" | "video" | "audio";
  lossy: boolean;
}

export interface MediaMetadata {
  title: string;
  creator: string | null;
  channel: string | null;
  uploader: string | null;
  thumbnail: string | null;
  duration: number | null;
  original_url: string;
  domain: string;
}

export interface VideoInfo extends MediaMetadata {
  platform: string;
  extractor: string;
  metadata: MediaMetadata;
  video_options: FormatOption[];
  audio_options: FormatOption[];
  recommended_quality: Partial<Record<Mode, string>>;
  available_capabilities: Record<Mode, boolean>;
}

export interface DownloadRequest {
  url: string;
  mode: Mode;
  stream: boolean;
  format_token: string;
}

export interface StatusMessage {
  type: "status";
  phase: "starting" | "merging" | "converting";
}

export interface ProgressMessage {
  type: "progress";
  phase: "downloading";
  stream: Mode;
  downloaded_bytes: number;
  total_bytes: number | null;
  percent: number | null;
  estimated: boolean;
  speed: number | null;
  eta: number | null;
}

export interface CompleteMessage {
  type: "complete";
  file_id: string;
  filename: string;
  size: number;
  container: string;
}

export interface ErrorMessage {
  type: "error";
  phase: "failed" | "cancelled";
  code: string;
  message: string;
}

export type ServerMessage =
  | StatusMessage
  | ProgressMessage
  | { type: "stream_ready"; filename: string; file_id: string }
  | CompleteMessage
  | ErrorMessage;

export interface JobState {
  size?: number;
  mode: Mode;
  phase: StatusMessage["phase"] | "downloading" | "complete" | "streaming";
  stream: Mode | null;
  progress: ProgressMessage | null;
  filename: string | null;
  file_id: string | null;
}

export interface UiError {
  headline: string;
  detail: string;
}
