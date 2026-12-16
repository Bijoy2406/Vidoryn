export interface FormatOption {
  label: string;
  format_selector: string;
  default?: boolean;
}

export interface VideoInfo {
  channel?: string | null;
  title: string | null;
  thumbnail: string | null;
  duration: number | null;
  video_options: FormatOption[];
  audio_options: FormatOption[];
}

export type Mode = "video" | "audio";

export interface DownloadRequest {
  url: string;
  mode: Mode;
  format_selector: string;
}

export interface StatusMessage {
  type: "status";
  phase: "starting" | "merging" | "converting";
}

export interface ProgressMessage {
  type: "progress";
  phase: "downloading";
  stream: "video" | "audio";
  downloaded_bytes: number;
  total_bytes: number | null;
  percent: number | null;
  estimated?: boolean;
  speed: number | null;
  eta: number | null;
}

export interface CompleteMessage {
  type: "complete";
  file_id: string;
  filename: string;
  size: number;
}

export interface ErrorMessage {
  type: "error";
  code: string;
  message: string;
}

export type ServerMessage =
  | StatusMessage
  | ProgressMessage
  | CompleteMessage
  | ErrorMessage;

export interface ApiErrorBody {
  error: { code: string; message: string };
}

export type JobPhase =
  | "starting"
  | "downloading"
  | "merging"
  | "converting"
  | "complete";

export interface JobState {
  size?: number;
  mode: Mode;
  phase: JobPhase;
  stream: "video" | "audio" | null;
  progress: ProgressMessage | null;
  filename: string | null;
  file_id: string | null;
}

export interface UiError {
  headline: string;
  detail: string;
}
