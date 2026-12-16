"use client";

import Image from "next/image";
import { useEffect, useRef, useState } from "react";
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
import Waves from "@/components/react-bits/Waves";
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

type Recent = { url: string; name: string; size: number | null };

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

  useEffect(
    () => () => {
      lookup.current?.abort();
      handle.current?.cancel();
    },
    [],
  );

  function fail(code: string, detail: string) {
    handle.current = null;
    setError({
      headline: ERROR_HEADLINES[code] ?? ERROR_HEADLINES.unknown,
      detail,
    });
    setJob(null);
  }
  function change(value: string) {
    lookup.current?.abort();
    setUrl(value);
    setInfo(null);
    setError(null);
  }
  async function fetchInfo(value: string) {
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
        fail("network_error", "Couldn’t reach the download server. Try again.");
    } finally {
      if (lookup.current === controller) setBusy(false);
    }
  }
  function message(m: ServerMessage) {
    if (m.type === "error") return fail(m.code, m.message);
    if (m.type === "complete" || m.type === "stream_ready") {
      setRecent((prev) =>
        [
          {
            url,
            name: m.filename,
            size: m.type === "complete" ? m.size : null,
          },
          ...prev,
        ].slice(0, 20),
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
          ...(m.type === "complete" || m.type === "stream_ready"
            ? {
                phase: m.type === "complete" ? "complete" : "streaming",
                filename: m.filename,
                size: m.type === "complete" ? m.size : undefined,
                file_id: m.file_id,
              }
            : m.type === "progress"
              ? { phase: m.phase, stream: m.stream, progress: m }
              : { phase: m.phase }),
        },
    );
  }
  function begin(mode: Mode, format_token: string, stream: boolean) {
    if (handle.current || !info) return;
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
      { url: info.original_url, mode, format_token, stream },
      message,
      () => fail("network_error", "Connection lost. Try downloading again."),
    );
  }
  function reset() {
    handle.current?.cancel();
    handle.current = null;
    setJob(null);
    if (job?.phase === "complete") change("");
  }
  function open(isHelp: boolean) {
    setHelp(isHelp);
    dialog.current?.showModal();
  }
  return (
    <>
      <div className="ambient-waves" aria-hidden="true">
        <Waves
          lineColor="#999999"
          accentColor="#d4d4d4"
          rotation={74}
          amplitude={86}
          spacing={9}
          speed={0.75}
          mouseStrength={0.55}
          clickRipple={false}
          intro={false}
          fade={0.35}
          opacity={0.64}
          dpr={1}
        />
      </div>
      <header>
        <div className="brand">
          <Image src="/clipharbor.png" width={35} height={35} alt="" unoptimized />
          ClipHarbor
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
          <h1>
            Video &amp; Audio <span>Downloader</span>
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
            <button disabled={busy} onClick={() => fetchInfo(url)}>
              Retry
            </button>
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
              Source quality
            </span>
            <i />
            <span>
              <Music2 />
              Audio extraction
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
        <span>© 2026 ClipHarbor</span>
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
              <strong>Paste a public media link</strong>
              <p>
                Choose Get formats to check a single video or audio track. Use
                only content you own or have permission to download.
              </p>
            </li>
            <li>
              <strong>Select your quality</strong>
              <p>
                Best Available keeps the original codecs. Check the source
                details before choosing a different quality or conversion.
              </p>
            </li>
            <li>
              <strong>Keep this tab open</strong>
              <p>
                Follow each stream’s progress here. Your browser downloads the
                prepared file once. ClipHarbor deletes it after transfer or after five
                minutes if unclaimed. For optional direct streaming, track
                progress and cancel in your browser’s downloads.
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
                {item.size != null && formatBytes(item.size)}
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
