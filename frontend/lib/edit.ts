import { BACKEND_URL, BACKEND_WS_URL } from "./config";
import type {
  EditRequest,
  EditorServerMessage,
  UploadedAudio,
} from "./types";

// ----- upload ---------------------------------------------------------------

export interface UploadResult extends UploadedAudio {}

interface UploadErrorBody {
  error?: { code?: string; message?: string };
  detail?: { error?: { code?: string; message?: string } } | string;
}

function extractUploadError(status: number, body: unknown): { code: string; message: string } {
  const bodyObj = body as UploadErrorBody;
  // FastAPI HTTPException 400 puts our {error:{code,message}} into `detail`.
  if (bodyObj && typeof bodyObj === "object" && bodyObj.detail && typeof bodyObj.detail === "object") {
    const inner = (bodyObj.detail as { error?: { code?: string; message?: string } }).error;
    if (inner) return { code: inner.code ?? "unknown", message: inner.message ?? `Upload failed (${status})` };
  }
  if (bodyObj && typeof bodyObj === "object" && bodyObj.error) {
    return {
      code: bodyObj.error.code ?? "unknown",
      message: bodyObj.error.message ?? `Upload failed (${status})`,
    };
  }
  return { code: "unknown", message: `Upload failed (${status})` };
}

export async function uploadAudio(file: File): Promise<UploadResult> {
  const form = new FormData();
  form.append("file", file, file.name);
  const response = await fetch(`${BACKEND_URL}/api/edit/upload`, {
    method: "POST",
    body: form,
  });
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    /* non-json */
  }
  if (!response.ok) {
    const { code, message } = extractUploadError(response.status, body);
    const err = new Error(message);
    (err as Error & { code?: string }).code = code;
    throw err;
  }
  return body as UploadResult;
}

export async function importDownloadedFile(fileId: string): Promise<UploadResult> {
  const response = await fetch(`${BACKEND_URL}/api/edit/import/${fileId}`, {
    method: "POST",
  });
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    /* non-json */
  }
  if (!response.ok) {
    const { code, message } = extractUploadError(response.status, body);
    const err = new Error(message);
    (err as Error & { code?: string }).code = code;
    throw err;
  }
  return body as UploadResult;
}

// ----- websocket edit session ----------------------------------------------

export interface EditHandle {
  cancel: () => void;
}

export function startEdit(
  request: EditRequest,
  onMessage: (message: EditorServerMessage) => void,
  onUnexpectedClose: () => void,
): EditHandle {
  const socket = new WebSocket(`${BACKEND_WS_URL}/api/ws/edit`);
  let finished = false;

  socket.onopen = () => socket.send(JSON.stringify(request));
  socket.onmessage = (event) => {
    const message = JSON.parse(event.data) as EditorServerMessage;
    if (message.type === "complete" || message.type === "error") {
      finished = true;
    }
    onMessage(message);
  };
  socket.onclose = () => {
    if (!finished) onUnexpectedClose();
  };

  return {
    cancel: () => {
      finished = true;
      socket.close();
    },
  };
}

// ----- helpers --------------------------------------------------------------

export function downloadUrl(fileId: string): string {
  return `${BACKEND_URL}/api/files/${fileId}`;
}

export function downloadUrlForJobFile(fileId: string): string {
  // Editor results always serve as a single zip bundle, since each
  // /api/files/{id}/{name} call deletes the whole job dir. A zip of one
  // file is harmless; a zip of many keeps the user from racing the
  // one-shot deletion.
  return `${BACKEND_URL}/api/files/${fileId}/bundle.zip`;
}
