"use client";

import { useEffect, useRef, useState } from "react";
import { formatBytes, formatDuration } from "@/lib/format";
import { ERROR_HEADLINES } from "@/lib/errors";
import {
  importDownloadedFile,
  startEdit,
  uploadAudio,
  downloadUrlForJobFile,
  type EditHandle,
} from "@/lib/edit";
import type {
  EditAction,
  EditParams,
  EditorProgressMessage,
  EditorServerMessage,
  UiError,
  UploadedAudio,
} from "@/lib/types";

type Phase = "encoding" | "separating" | "loading_model" | "done";

interface ActiveJob {
  action: EditAction;
  phase: Phase;
  progress: EditorProgressMessage | null;
  // Per-chunk state for split_* actions.
  chunk: number;
  totalChunks: number;
  files: { label: string; filename: string; size: number }[];
  job_id: string | null;
  uploads: UploadedAudio[]; // snapshot of the files used for this job
}

function toError(code: string, message: string): UiError {
  return {
    headline: ERROR_HEADLINES[code] ?? ERROR_HEADLINES.unknown,
    detail: message,
  };
}

const ACTIONS: { id: EditAction; label: string; helper: string }[] = [
  { id: "trim", label: "Trim", helper: "Cut a section. Stream-copy (lossless, very fast)." },
  { id: "split_times", label: "Split at times", helper: "Cut at specific timestamps. Stream-copy." },
  { id: "split_silence", label: "Split on silence", helper: "Detect silences and split between them." },
  { id: "split_fixed", label: "Split every N seconds", helper: "Equal-length chunks. Stream-copy." },
  { id: "merge", label: "Merge multiple", helper: "Concatenate 2+ uploads. Stream-copy." },
  { id: "normalize", label: "Normalize loudness", helper: "Re-encode to target LUFS." },
  { id: "separate", label: "Separate vocals / music", helper: "Demucs. Slow; needs editor deps." },
];

function uploadsInOrder(uploads: UploadedAudio[]): UploadedAudio[] {
  return [...uploads].sort((a, b) => a.display_name.localeCompare(b.display_name));
}

export default function EditPanel() {
  const [uploads, setUploads] = useState<UploadedAudio[]>([]);
  const [uploading, setUploading] = useState(false);
  const [action, setAction] = useState<EditAction>("trim");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [job, setJob] = useState<ActiveJob | null>(null);
  const [error, setError] = useState<UiError | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const handleRef = useRef<EditHandle | null>(null);

  // Action form fields
  const [trimStart, setTrimStart] = useState("0");
  const [trimEnd, setTrimEnd] = useState("10");
  const [splitTimesRaw, setSplitTimesRaw] = useState("30, 60, 90");
  const [splitNoiseDb, setSplitNoiseDb] = useState("-30");
  const [splitMinDur, setSplitMinDur] = useState("0.5");
  const [splitFixedSeconds, setSplitFixedSeconds] = useState("30");
  const [targetLufs, setTargetLufs] = useState("-16");
  const [separationModel, setSeparationModel] = useState<"htdemucs" | "htdemucs_ft" | "mdx_q">("htdemucs");
  const [separationStems, setSeparationStems] = useState<2 | 4>(4);

  // ----- derived helpers ----------------------------------------------------
  const trimmedUploads = uploadsInOrder(uploads);

  function toggleSelect(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  // ----- message handler ----------------------------------------------------
  function onMessage(message: EditorServerMessage) {
    if (message.type === "status") {
      setJob((prev) =>
        prev
          ? { ...prev, phase: "encoding", progress: null, chunk: 0, totalChunks: 0 }
          : prev,
      );
    } else if (message.type === "progress") {
      setJob((prev) =>
        prev
          ? {
              ...prev,
              phase: message.phase as Phase,
              progress: message,
              chunk: message.chunk ?? prev.chunk,
              totalChunks: message.total_chunks ?? prev.totalChunks,
            }
          : prev,
      );
    } else if (message.type === "complete") {
      setJob((prev) =>
        prev
          ? {
              ...prev,
              phase: "done",
              progress: null,
              files: message.files,
              job_id: message.job_id,
            }
          : prev,
      );
    } else if (message.type === "error") {
      setJob(null);
      setError(toError(message.code, message.message));
    }
  }

  // ----- upload -------------------------------------------------------------
  async function onFilePicked(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = ""; // allow re-picking same file
    if (!file) return;
    setError(null);
    setInfo(null);
    setUploading(true);
    try {
      const result = await uploadAudio(file);
      setUploads((prev) => [...prev, result]);
      setSelected((prev) => new Set(prev).add(result.upload_id));
    } catch (exc) {
      const code = (exc as Error & { code?: string }).code ?? "unknown";
      const message = exc instanceof Error ? exc.message : "Upload failed";
      setError(toError(code, message));
    } finally {
      setUploading(false);
    }
  }

  // ----- import from a finished download -----------------------------------
  async function importFileId(fileId: string) {
    setError(null);
    setInfo(null);
    try {
      const result = await importDownloadedFile(fileId);
      setUploads((prev) => [...prev, result]);
      setSelected((prev) => new Set(prev).add(result.upload_id));
      setInfo(`Imported ${result.display_name} (${formatDuration(result.duration)})`);
    } catch (exc) {
      const code = (exc as Error & { code?: string }).code ?? "unknown";
      const message = exc instanceof Error ? exc.message : "Import failed";
      setError(toError(code, message));
    }
  }

  // expose a global hook so the download tab can hand files here
  useEffect(() => {
    interface Win {
      __ytEditImport?: (fileId: string) => void;
    }
    const w = window as unknown as Win;
    w.__ytEditImport = (fileId: string) => {
      void importFileId(fileId);
    };
    return () => {
      delete w.__ytEditImport;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ----- run action ---------------------------------------------------------
  function startAction() {
    setError(null);
    setInfo(null);
    setJob(null);

    const chosen = trimmedUploads.filter((u) => selected.has(u.upload_id));
    if (action === "merge") {
      if (chosen.length < 2) {
        setError(toError("invalid_request", "Pick at least 2 files to merge."));
        return;
      }
    } else {
      if (chosen.length !== 1) {
        setError(toError("invalid_request", "Pick exactly 1 file for this action."));
        return;
      }
    }

    let params: EditParams;
    try {
      params = buildParams(action, {
        trimStart,
        trimEnd,
        splitTimesRaw,
        splitNoiseDb,
        splitMinDur,
        splitFixedSeconds,
        targetLufs,
        separationModel,
        separationStems,
      });
    } catch (exc) {
      setError(toError("invalid_request", exc instanceof Error ? exc.message : "Bad parameters"));
      return;
    }

    setJob({
      action,
      phase: "encoding",
      progress: null,
      chunk: 0,
      totalChunks: 0,
      files: [],
      job_id: null,
      uploads: chosen,
    });

    handleRef.current = startEdit(
      { action, params, upload_ids: chosen.map((u) => u.upload_id) },
      onMessage,
      () => {
        setJob(null);
        setError(toError("network", "Connection to the backend closed unexpectedly."));
      },
    );
  }

  function cancel() {
    handleRef.current?.cancel();
    handleRef.current = null;
    setJob(null);
  }

  function clearResults() {
    handleRef.current?.cancel();
    handleRef.current = null;
    setJob(null);
  }

  function removeUpload(id: string) {
    setUploads((prev) => prev.filter((u) => u.upload_id !== id));
    setSelected((prev) => {
      const next = new Set(prev);
      next.delete(id);
      return next;
    });
  }

  // ----- render -------------------------------------------------------------
  return (
    <div className="space-y-6">
      {/* Library of uploads */}
      <section className="rounded-xl border border-slate-800 bg-slate-900 p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-semibold">1. Your files</h2>
          <label className="cursor-pointer rounded-lg bg-sky-600 px-4 py-2 text-sm font-semibold hover:bg-sky-500">
            {uploading ? "Uploading…" : "Upload audio"}
            <input
              type="file"
              accept="audio/*,.mp3,.m4a,.wav,.flac,.ogg,.opus,.aac,.wma"
              className="hidden"
              onChange={onFilePicked}
              disabled={uploading}
            />
          </label>
        </div>

        {trimmedUploads.length === 0 ? (
          <p className="text-sm text-slate-400">
            Upload an audio file (MP3, M4A, WAV, FLAC, OGG, Opus, AAC) to get started.
          </p>
        ) : (
          <ul className="space-y-2 text-sm">
            {trimmedUploads.map((u) => {
              const isSelected = selected.has(u.upload_id);
              return (
                <li
                  key={u.upload_id}
                  className={`flex items-center justify-between gap-3 rounded-lg border px-3 py-2 ${
                    isSelected
                      ? "border-sky-600 bg-sky-950/40"
                      : "border-slate-800 bg-slate-950"
                  }`}
                >
                  <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-3">
                    <input
                      type={action === "merge" ? "checkbox" : "radio"}
                      name="upload-selection"
                      checked={isSelected}
                      onChange={() => toggleSelect(u.upload_id)}
                      disabled={!!job}
                    />
                    <div className="min-w-0">
                      <p className="truncate font-medium">{u.display_name}</p>
                      <p className="text-xs text-slate-400">
                        {formatDuration(u.duration)} · {u.sample_rate} Hz · {u.channels}ch ·{" "}
                        {formatBytes(u.size)}
                      </p>
                    </div>
                  </label>
                  <button
                    type="button"
                    onClick={() => removeUpload(u.upload_id)}
                    className="text-xs text-slate-500 underline hover:text-red-300"
                    disabled={!!job}
                  >
                    remove
                  </button>
                </li>
              );
            })}
          </ul>
        )}

        {info && <p className="text-sm text-emerald-400">{info}</p>}
      </section>

      {/* Action picker + form */}
      <section className="rounded-xl border border-slate-800 bg-slate-900 p-6 space-y-4">
        <h2 className="font-semibold">2. Choose an action</h2>

        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
          {ACTIONS.map((a) => (
            <button
              key={a.id}
              type="button"
              onClick={() => setAction(a.id)}
              disabled={!!job}
              className={`rounded-lg border px-3 py-2 text-left text-sm ${
                action === a.id
                  ? "border-sky-500 bg-sky-950/60"
                  : "border-slate-700 bg-slate-950 hover:border-slate-500"
              }`}
            >
              <p className="font-semibold">{a.label}</p>
              <p className="text-xs text-slate-400">{a.helper}</p>
            </button>
          ))}
        </div>

        <ActionForm
          action={action}
          trimStart={trimStart}
          trimEnd={trimEnd}
          setTrimStart={setTrimStart}
          setTrimEnd={setTrimEnd}
          splitTimesRaw={splitTimesRaw}
          setSplitTimesRaw={setSplitTimesRaw}
          splitNoiseDb={splitNoiseDb}
          setSplitNoiseDb={setSplitNoiseDb}
          splitMinDur={splitMinDur}
          setSplitMinDur={setSplitMinDur}
          splitFixedSeconds={splitFixedSeconds}
          setSplitFixedSeconds={setSplitFixedSeconds}
          targetLufs={targetLufs}
          setTargetLufs={setTargetLufs}
          separationModel={separationModel}
          setSeparationModel={setSeparationModel}
          separationStems={separationStems}
          setSeparationStems={setSeparationStems}
        />

        <div className="flex flex-wrap gap-2 pt-2">
          <button
            type="button"
            onClick={startAction}
            disabled={!!job || trimmedUploads.length === 0}
            className="rounded-lg bg-emerald-600 px-5 py-2 text-sm font-semibold hover:bg-emerald-500 disabled:opacity-50"
          >
            Run
          </button>
          {job && job.phase !== "done" && (
            <button
              type="button"
              onClick={cancel}
              className="rounded-lg bg-slate-700 px-4 py-2 text-sm hover:bg-slate-600"
            >
              Cancel
            </button>
          )}
        </div>
      </section>

      {/* Error */}
      {error && (
        <div className="rounded-lg border border-red-800 bg-red-950/60 p-4">
          <p className="font-semibold text-red-300">{error.headline}</p>
          <p className="mt-1 break-words text-sm text-red-400">{error.detail}</p>
        </div>
      )}

      {/* Active job / results */}
      {job && (
        <section className="rounded-xl border border-slate-800 bg-slate-900 p-6 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="font-semibold">
              {job.phase === "done" ? "Result" : "Working…"}
            </h2>
            <p className="text-3xl font-bold tabular-nums">
              {job.phase === "done"
                ? "100%"
                : job.progress?.percent != null
                  ? `${job.progress.percent.toFixed(1)}%`
                  : "—"}
            </p>
          </div>

          <p className="text-sm text-slate-400">
            {labelForJob(job)}
          </p>

          <div className="h-3 w-full overflow-hidden rounded-full bg-slate-800">
            <div
              className="h-full bg-sky-500"
              style={{
                width: `${
                  job.phase === "done"
                    ? 100
                    : Math.max(0, Math.min(100, job.progress?.percent ?? 0))
                }%`,
              }}
            />
          </div>

          {job.files.length > 0 && job.job_id && (
            <div className="space-y-2 text-sm">
              <ul className="space-y-1 text-xs text-slate-400">
                {job.files.map((f) => (
                  <li key={f.filename} className="flex justify-between gap-2">
                    <span className="truncate font-mono">{f.filename}</span>
                    <span className="tabular-nums">{formatBytes(f.size)}</span>
                  </li>
                ))}
              </ul>
              <a
                href={downloadUrlForJobFile(job.job_id!)}
                download={`edit_${job.job_id!.slice(0, 8)}.zip`}
                className="block rounded-lg bg-sky-600 px-4 py-2 text-center text-sm font-semibold hover:bg-sky-500"
              >
                Download all ({job.files.length} file{job.files.length === 1 ? "" : "s"})
              </a>
            </div>
          )}

          {job.phase === "done" && (
            <button
              type="button"
              onClick={clearResults}
              className="rounded-lg bg-slate-700 px-4 py-2 text-sm hover:bg-slate-600"
            >
              Clear
            </button>
          )}
        </section>
      )}
    </div>
  );
}

function labelForJob(job: ActiveJob): string {
  if (job.phase === "loading_model") return "Loading Demucs model…";
  if (job.phase === "separating") return "Separating stems with Demucs…";
  if (job.phase === "done") {
    const n = job.files.length;
    return `Done — ${n} file${n === 1 ? "" : "s"} ready.`;
  }
  if (job.action.startsWith("split")) {
    if (job.totalChunks > 0) {
      return `Chunk ${Math.min(job.chunk + 1, job.totalChunks)} of ${job.totalChunks}`;
    }
    return "Scanning…";
  }
  return "Processing…";
}

// ----- form fields --------------------------------------------------------

interface ActionFormProps {
  action: EditAction;
  trimStart: string;
  trimEnd: string;
  setTrimStart: (s: string) => void;
  setTrimEnd: (s: string) => void;
  splitTimesRaw: string;
  setSplitTimesRaw: (s: string) => void;
  splitNoiseDb: string;
  setSplitNoiseDb: (s: string) => void;
  splitMinDur: string;
  setSplitMinDur: (s: string) => void;
  splitFixedSeconds: string;
  setSplitFixedSeconds: (s: string) => void;
  targetLufs: string;
  setTargetLufs: (s: string) => void;
  separationModel: "htdemucs" | "htdemucs_ft" | "mdx_q";
  setSeparationModel: (s: "htdemucs" | "htdemucs_ft" | "mdx_q") => void;
  separationStems: 2 | 4;
  setSeparationStems: (n: 2 | 4) => void;
}

function ActionForm(p: ActionFormProps) {
  if (p.action === "trim") {
    return (
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="text-sm">
          <span className="block text-slate-400">Start (seconds)</span>
          <input
            type="number"
            min="0"
            step="0.01"
            value={p.trimStart}
            onChange={(e) => p.setTrimStart(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2"
          />
        </label>
        <label className="text-sm">
          <span className="block text-slate-400">End (seconds)</span>
          <input
            type="number"
            min="0"
            step="0.01"
            value={p.trimEnd}
            onChange={(e) => p.setTrimEnd(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2"
          />
        </label>
      </div>
    );
  }
  if (p.action === "split_times") {
    return (
      <label className="block text-sm">
        <span className="block text-slate-400">
          Cut times in seconds (comma-separated)
        </span>
        <input
          type="text"
          value={p.splitTimesRaw}
          onChange={(e) => p.setSplitTimesRaw(e.target.value)}
          placeholder="30, 60, 90"
          className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2"
        />
      </label>
    );
  }
  if (p.action === "split_silence") {
    return (
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="text-sm">
          <span className="block text-slate-400">Silence threshold (dB)</span>
          <input
            type="number"
            step="1"
            value={p.splitNoiseDb}
            onChange={(e) => p.setSplitNoiseDb(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2"
          />
        </label>
        <label className="text-sm">
          <span className="block text-slate-400">Min silence (seconds)</span>
          <input
            type="number"
            min="0.1"
            step="0.1"
            value={p.splitMinDur}
            onChange={(e) => p.setSplitMinDur(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2"
          />
        </label>
      </div>
    );
  }
  if (p.action === "split_fixed") {
    return (
      <label className="block text-sm">
        <span className="block text-slate-400">Seconds per chunk</span>
        <input
          type="number"
          min="1"
          step="1"
          value={p.splitFixedSeconds}
          onChange={(e) => p.setSplitFixedSeconds(e.target.value)}
          className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2"
        />
      </label>
    );
  }
  if (p.action === "merge") {
    return (
      <p className="text-sm text-slate-400">
        Files are concatenated in the order shown above. Reorder by removing and re-selecting.
      </p>
    );
  }
  if (p.action === "normalize") {
    return (
      <label className="block text-sm">
        <span className="block text-slate-400">Target loudness (LUFS)</span>
        <input
          type="number"
          step="0.5"
          value={p.targetLufs}
          onChange={(e) => p.setTargetLufs(e.target.value)}
          className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2"
        />
        <span className="mt-1 block text-xs text-slate-500">
          −14 (streaming) · −16 (podcast) · −23 (broadcast)
        </span>
      </label>
    );
  }
  // separate
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <label className="text-sm">
        <span className="block text-slate-400">Demucs model</span>
        <select
          value={p.separationModel}
          onChange={(e) =>
            p.setSeparationModel(e.target.value as "htdemucs" | "htdemucs_ft" | "mdx_q")
          }
          className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2"
        >
          <option value="htdemucs">htdemucs (default, 4-stem)</option>
          <option value="htdemucs_ft">htdemucs_ft (slower, higher quality)</option>
          <option value="mdx_q">mdx_q (fastest)</option>
        </select>
      </label>
      <label className="text-sm">
        <span className="block text-slate-400">Stems</span>
        <select
          value={p.separationStems}
          onChange={(e) => p.setSeparationStems(Number(e.target.value) as 2 | 4)}
          className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2"
        >
          <option value="4">4 — vocals / drums / bass / other</option>
          <option value="2">2 — vocals / instrumental</option>
        </select>
      </label>
    </div>
  );
}

// ----- params validation --------------------------------------------------

function buildParams(
  action: EditAction,
  f: {
    trimStart: string;
    trimEnd: string;
    splitTimesRaw: string;
    splitNoiseDb: string;
    splitMinDur: string;
    splitFixedSeconds: string;
    targetLufs: string;
    separationModel: "htdemucs" | "htdemucs_ft" | "mdx_q";
    separationStems: 2 | 4;
  },
): EditParams {
  const num = (s: string, label: string): number => {
    const v = Number(s);
    if (!Number.isFinite(v)) throw new Error(`${label} must be a number`);
    return v;
  };
  if (action === "trim") {
    return { start: num(f.trimStart, "Start"), end: num(f.trimEnd, "End") };
  }
  if (action === "split_times") {
    const times = f.splitTimesRaw
      .split(/[,\s]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (!times.length) throw new Error("Add at least one cut time");
    return { times };
  }
  if (action === "split_silence") {
    return {
      noise_db: num(f.splitNoiseDb, "noise_db"),
      min_dur: num(f.splitMinDur, "min_dur"),
    };
  }
  if (action === "split_fixed") {
    return { seconds: num(f.splitFixedSeconds, "seconds") };
  }
  if (action === "merge") {
    return {};
  }
  if (action === "normalize") {
    return { target_lufs: num(f.targetLufs, "target_lufs") };
  }
  return { model: f.separationModel, stems: f.separationStems };
}
