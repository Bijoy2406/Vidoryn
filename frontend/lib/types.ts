export interface FormatOption {
  label: string;
  format_selector: string;
  default?: boolean;
}

export interface VideoInfo {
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

// ----- editor protocol --------------------------------------------------------

export type EditAction =
  | "trim"
  | "split_times"
  | "split_silence"
  | "split_fixed"
  | "merge"
  | "normalize"
  | "separate";

export interface EditTrimParams {
  start: number;
  end: number;
}
export interface EditSplitTimesParams {
  times: string[]; // free-form user input; backend parses
}
export interface EditSplitSilenceParams {
  noise_db: number;
  min_dur: number;
}
export interface EditSplitFixedParams {
  seconds: number;
}
export interface EditNormalizeParams {
  target_lufs: number;
}
export interface EditSeparateParams {
  model: "htdemucs" | "htdemucs_ft" | "mdx_q";
  stems: 2 | 4;
}
export interface EditMergeParams {}

export type EditParams =
  | EditTrimParams
  | EditSplitTimesParams
  | EditSplitSilenceParams
  | EditSplitFixedParams
  | EditNormalizeParams
  | EditSeparateParams
  | EditMergeParams;

export interface EditRequest {
  action: EditAction;
  params: EditParams;
  upload_ids: string[];
}

export interface UploadedAudio {
  upload_id: string;
  filename: string;
  display_name: string;
  size: number;
  duration: number;
  sample_rate: number;
  channels: number;
  codec: string | null;
}

export interface EditorFile {
  label: string;
  filename: string;
  size: number;
}

export interface EditorStatusMessage {
  type: "status";
  phase: "starting";
}
export interface EditorProgressMessage {
  type: "progress";
  phase: "encoding" | "separating" | "loading_model" | "done";
  percent: number | null;
  stream: "audio";
  chunk?: number;
  total_chunks?: number;
}
export interface EditorCompleteMessage {
  type: "complete";
  job_id: string;
  files: EditorFile[];
}
export interface EditorErrorMessage {
  type: "error";
  code: string;
  message: string;
}

export type EditorServerMessage =
  | EditorStatusMessage
  | EditorProgressMessage
  | EditorCompleteMessage
  | EditorErrorMessage;
