"use client";

import { useRef, useState } from "react";
import DownloadProgress from "@/components/DownloadProgress";
import EditPanel from "@/components/EditPanel";
import UrlForm from "@/components/UrlForm";
import VideoInfoCard from "@/components/VideoInfoCard";
import { BACKEND_URL } from "@/lib/config";
import { ERROR_HEADLINES } from "@/lib/errors";
import { startDownload, type DownloadHandle } from "@/lib/ws";
import type {
  ApiErrorBody,
  JobState,
  Mode,
  ServerMessage,
  UiError,
  VideoInfo,
} from "@/lib/types";

function toError(code: string, message: string): UiError {
  return {
    headline: ERROR_HEADLINES[code] ?? ERROR_HEADLINES.unknown,
    detail: message,
  };
}

export default function Home() {
  const [tab, setTab] = useState<"download" | "edit">("download");
  const [url, setUrl] = useState("");
  const [fetching, setFetching] = useState(false);
  const [info, setInfo] = useState<VideoInfo | null>(null);
  const [job, setJob] = useState<JobState | null>(null);
  const [error, setError] = useState<UiError | null>(null);
  const handleRef = useRef<DownloadHandle | null>(null);

  async function fetchInfo(nextUrl: string) {
    setUrl(nextUrl);
    setError(null);
    setInfo(null);
    setJob(null);
    setFetching(true);
    try {
      const response = await fetch(`${BACKEND_URL}/api/info`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: nextUrl }),
      });
      const data = await response.json();
      if (!response.ok) {
        const body = data as ApiErrorBody;
        setError(toError(body.error?.code ?? "unknown", body.error?.message ?? "Unexpected response"));
        return;
      }
      setInfo(data as VideoInfo);
    } catch (exc) {
      setError(
        toError("network", exc instanceof Error ? exc.message : "Could not reach the backend"),
      );
    } finally {
      setFetching(false);
    }
  }

  function onMessage(message: ServerMessage) {
    if (message.type === "status") {
      setJob((prev) => (prev ? { ...prev, phase: message.phase, progress: null } : prev));
    } else if (message.type === "progress") {
      setJob((prev) =>
        prev ? { ...prev, phase: "downloading", stream: message.stream, progress: message } : prev,
      );
    } else if (message.type === "complete") {
      setJob((prev) =>
        prev
          ? { ...prev, phase: "complete", filename: message.filename, file_id: message.file_id, progress: null }
          : prev,
      );
      const anchor = document.createElement("a");
      anchor.href = `${BACKEND_URL}/api/files/${message.file_id}`;
      anchor.download = message.filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
    } else if (message.type === "error") {
      setJob(null);
      setError(toError(message.code, message.message));
    }
  }

  function beginDownload(mode: Mode, formatSelector: string) {
    setError(null);
    setJob({ mode, phase: "starting", stream: null, progress: null, filename: null, file_id: null });
    handleRef.current = startDownload(
      { url, mode, format_selector: formatSelector },
      onMessage,
      () => {
        setJob(null);
        setError(toError("network", "Connection to the backend closed unexpectedly."));
      },
    );
  }

  function reset() {
    handleRef.current?.cancel();
    handleRef.current = null;
    setJob(null);
    setError(null);
  }

  return (
    <main className="flex min-h-screen flex-col items-center bg-slate-950 px-4 py-16 text-slate-100">
      <div className="w-full max-w-2xl space-y-6">
        <header className="space-y-2 text-center">
          <h1 className="text-3xl font-bold">YouTube Downloader</h1>
          <p className="text-sm text-slate-400">
            Personal use only — download content you have the rights to.
          </p>
        </header>

        <div className="flex rounded-lg border border-slate-700 p-1 text-sm font-medium">
          {(["download", "edit"] as const).map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => {
                setError(null);
                setTab(t);
              }}
              className={`flex-1 rounded-md px-3 py-2 ${
                tab === t ? "bg-sky-600" : "text-slate-400 hover:text-slate-200"
              }`}
            >
              {t === "download" ? "Download" : "Audio editor"}
            </button>
          ))}
        </div>

        {tab === "download" ? (
          <>
            <UrlForm disabled={fetching || job !== null} onSubmit={fetchInfo} />

            {fetching && (
              <p className="animate-pulse text-center text-slate-400">Fetching video info…</p>
            )}

            {error && (
              <div className="rounded-lg border border-red-800 bg-red-950/60 p-4">
                <p className="font-semibold text-red-300">{error.headline}</p>
                <p className="mt-1 break-words text-sm text-red-400">{error.detail}</p>
              </div>
            )}

            {info && !job && !fetching && (
              <VideoInfoCard info={info} onDownload={beginDownload} />
            )}

            {job && (
              <DownloadProgress
                job={job}
                onReset={reset}
                onEditInEditor={(fileId) => {
                  setTab("edit");
                  setError(null);
                  (window as unknown as { __ytEditImport?: (id: string) => void })
                    .__ytEditImport?.(fileId);
                }}
              />
            )}
          </>
        ) : (
          <>
            {error && (
              <div className="rounded-lg border border-red-800 bg-red-950/60 p-4">
                <p className="font-semibold text-red-300">{error.headline}</p>
                <p className="mt-1 break-words text-sm text-red-400">{error.detail}</p>
              </div>
            )}
            <EditPanel />
          </>
        )}
      </div>
    </main>
  );
}
