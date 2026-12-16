import { downloadSocketUrl } from "./config";
import type { DownloadRequest, ServerMessage } from "./types";

export interface DownloadHandle {
  cancel: () => void;
}

export function startDownload(
  request: DownloadRequest,
  onMessage: (message: ServerMessage) => void,
  onUnexpectedClose: () => void,
): DownloadHandle {
  const socket = new WebSocket(downloadSocketUrl());
  let finished = false;

  socket.onopen = () => socket.send(JSON.stringify(request));
  socket.onmessage = (event) => {
    if (finished) return;
    const message = JSON.parse(event.data) as ServerMessage;
    if (
      message.type === "complete" ||
      message.type === "stream_ready" ||
      message.type === "error"
    ) {
      finished = true;
    }
    onMessage(message);
  };
  // A close without a terminal message is an error, never silent.
  socket.onclose = () => {
    if (!finished) onUnexpectedClose();
  };

  return {
    cancel: () => {
      finished = true; // deliberate close is not an "unexpected" one
      if (socket.readyState === WebSocket.OPEN)
        socket.send(JSON.stringify({ type: "cancel" }));
      socket.close();
    },
  };
}
