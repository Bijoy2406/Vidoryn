"use client";

import { useRef, useState } from "react";
import {
  CircleHelp,
  History,
  Music2,
  MonitorPlay,
  ShieldCheck,
  X,
  ArrowUpRight,
  Trash2,
  AlertCircle,
} from "lucide-react";
import Sky from "@/components/Sky";
import DownloadProgress from "@/components/DownloadProgress";
import UrlForm from "@/components/UrlForm";
import VideoInfoCard from "@/components/VideoInfoCard";
import { BACKEND_URL } from "@/lib/config";
import { ERROR_HEADLINES } from "@/lib/errors";
import { startDownload, type DownloadHandle } from "@/lib/ws";
import type {
  JobState,
  Mode,
  ServerMessage,
  UiError,
  VideoInfo,
} from "@/lib/types";
import { formatBytes } from "@/lib/format";

type Recent = { url: string; name: string; size: number };

export default function Home() {
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [info, setInfo] = useState<VideoInfo | null>(null);
  const [job, setJob] = useState<JobState | null>(null);
  const [error, setError] = useState<UiError | null>(null);
  const [recent, setRecent] = useState<Recent[]>([]);
  const [help, setHelp] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const handle = useRef<DownloadHandle | null>(null);
  const lookup = useRef<AbortController | null>(null);

  function fail(code: string, detail: string) {
    setError({
      headline: ERROR_HEADLINES[code] ?? ERROR_HEADLINES.unknown,
      detail,
    });
    setJob(null);
  }
  function change(value: string) {
    setUrl(value);
    setInfo(null);
    setError(null);
  }
  async function fetchInfo(value: string) {
    lookup.current?.abort();
    change(value);
    const controller = new AbortController();
    lookup.current = controller;
    setBusy(true);
    try {
      const response = await fetch(BACKEND_URL + "/api/info", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: value }),
        signal: controller.signal,
      });
      const data = await response.json();
      if (controller.signal.aborted) return;
      if (!response.ok)
        fail(
          data.error?.code,
          data.error?.message ?? "Unable to fetch formats.",
        );
      else setInfo(data);
    } catch {
      if (!controller.signal.aborted)
        fail("network", "Couldn’t reach the download server. Try again.");
    } finally {
      if (lookup.current === controller) setBusy(false);
    }
  }
  function message(m: ServerMessage) {
    if (m.type === "error") return fail(m.code, m.message);
    if (m.type === "complete") {
      setRecent((prev) =>
        [{ url, name: m.filename, size: m.size }, ...prev].slice(0, 20),
      );
      const a = document.createElement("a");
      a.href = BACKEND_URL + "/api/files/" + m.file_id;
      a.download = m.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
    }
    setJob(
      (prev) =>
        prev && {
          ...prev,
          progress: null,
          ...(m.type === "complete"
            ? {
                phase: "complete",
                filename: m.filename,
                size: m.size,
                file_id: m.file_id,
              }
            : m.type === "progress"
              ? { phase: m.phase, stream: m.stream, progress: m }
              : { phase: m.phase }),
        },
    );
  }
  function begin(mode: Mode, format_selector: string) {
    setError(null);
    setJob({
      mode,
      phase: "starting",
      progress: null,
      stream: null,
      filename: null,
      file_id: null,
    });
    handle.current = startDownload(
      { url, mode, format_selector },
      message,
      () => fail("network", "Connection lost. Try downloading again."),
    );
  }
  function reset() {
    handle.current?.cancel();
    setJob(null);
    if (job?.phase === "complete") change("");
  }
  function open(isHelp: boolean) {
    setHelp(isHelp);
    dialog.current?.showModal();
  }
  return (
    <>
      <Sky />
      <header>
        <div className="brand">
          <svg width="35" height="35" viewBox="0 0 36 36" aria-hidden>
            <path fill="#c6a6ff" d="M1 5h10l12 21-5 8z" />
            <path fill="#9259ff" d="M16 5h19L24 24l-5-9 2-3z" />
          </svg>
          Flux
        </div>
        <nav>
          <button onClick={() => open(false)}>
            <History />
            History
          </button>
          <i />
          <button onClick={() => open(true)}>
            <CircleHelp />
            How it works
          </button>
        </nav>
      </header>
      <main className={info || error ? "compact" : ""}>
        <div className="hero">
          <div className="orbit" />
          <h1>
            YouTube <span>Downloader</span>
          </h1>
          {!info && <p>Save videos and audio in the quality you choose.</p>}
        </div>
        {!job && (
          <UrlForm
            value={url}
            busy={busy}
            onChange={change}
            onSubmit={fetchInfo}
            cancel={() => lookup.current?.abort()}
          />
        )}
        {error && (
          <div role="alert" className="panel">
            <AlertCircle />
            <div>
              <strong>{error.headline}</strong>
              <p>{error.detail}</p>
            </div>
            <button aria-label="Dismiss error" onClick={() => setError(null)}>
              <X />
            </button>
          </div>
        )}
        {info ? (
          <VideoInfoCard info={info} onDownload={begin}>
            {job && <DownloadProgress job={job} onReset={reset} />}
          </VideoInfoCard>
        ) : (
          <div className="features">
            <span>
              <MonitorPlay />
              4K video
            </span>
            <i />
            <span>
              <Music2 />
              MP3 audio
            </span>
            <i />
            <span>
              <ShieldCheck />
              Auto-delete
            </span>
          </div>
        )}
      </main>
      <footer>
        <span>© 2026 Flux</span>
        <span>Only download content you have permission to use.</span>
      </footer>
      <dialog ref={dialog} aria-labelledby="heading">
        <div className="line">
          <h2 id="heading">{help ? "How it works" : "Download history"}</h2>
          <button aria-label="Close" onClick={() => dialog.current?.close()}>
            <X />
          </button>
        </div>
        {help ? (
          <ol>
            <li>
              <strong>Paste a YouTube link</strong>
              <p>
                Choose Fetch video to see the available formats for a single
                video or Short.
              </p>
            </li>
            <li>
              <strong>Select your quality</strong>
              <p>
                Pick a video resolution or MP3 source bitrate. Options depend on
                the original upload.
              </p>
            </li>
            <li>
              <strong>Keep this tab open</strong>
              <p>
                Each stream has its own progress and ETA. After processing, your
                browser takes over. The server deletes the file after transfer.
                Unclaimed files expire in five minutes.
              </p>
            </li>
          </ol>
        ) : (
          <>
            <p>
              {recent.length
                ? "Select a file to fetch its link again. History clears on reload."
                : "No downloads in this session yet."}
            </p>
            {recent.map((item, index) => (
              <button
                className="recent"
                key={index}
                disabled={!!job || busy}
                onClick={() => {
                  dialog.current?.close();
                  fetchInfo(item.url);
                }}
              >
                <span>{item.name}</span>
                {formatBytes(item.size)}
                <ArrowUpRight />
              </button>
            ))}
            {!!recent.length && (
              <button onClick={() => setRecent([])}>
                <Trash2 />
                Clear history
              </button>
            )}
          </>
        )}
      </dialog>
    </>
  );
}
