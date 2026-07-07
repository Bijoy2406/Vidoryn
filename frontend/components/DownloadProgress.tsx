"use client";

import { formatBytes, formatEta, formatSpeed } from "@/lib/format";
import type { JobState } from "@/lib/types";

export default function DownloadProgress({
  job,
  onReset,
  onEditInEditor,
}: {
  job: JobState;
  onReset: () => void;
  onEditInEditor?: (fileId: string) => void;
}) {
  const { mode, phase, stream, progress, filename } = job;

  const label =
    phase === "starting"
      ? "Starting…"
      : phase === "merging"
        ? "Merging…"
        : phase === "converting"
          ? "Converting to MP3…"
          : phase === "complete"
            ? "Done"
            : mode === "audio" || stream === "audio"
              ? "Downloading audio…"
              : "Downloading video…";

  const indeterminate =
    phase === "starting" || phase === "merging" || phase === "converting";

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900 p-6 space-y-4">
      <div className="flex items-center justify-between">
        <p className="font-medium">{label}</p>
        <p className="text-3xl font-bold tabular-nums">
          {phase === "complete"
            ? "100%"
            : progress?.percent != null
              ? `${progress.percent.toFixed(1)}%`
              : "—"}
        </p>
      </div>

      <div className="h-3 w-full overflow-hidden rounded-full bg-slate-800">
        {indeterminate ? (
          <div className="h-full w-full animate-pulse bg-sky-600/70" />
        ) : (
          // No CSS transition: the bar jumps to each real value (spec forbids
          // visual interpolation between reported values).
          <div
            className="h-full bg-sky-500"
            style={{ width: `${phase === "complete" ? 100 : (progress?.percent ?? 0)}%` }}
          />
        )}
      </div>

      {phase === "downloading" && (
        <dl className="grid grid-cols-3 gap-2 text-center text-sm">
          <div>
            <dt className="text-slate-400">Speed</dt>
            <dd className="font-semibold tabular-nums">{formatSpeed(progress?.speed ?? null)}</dd>
          </div>
          <div>
            <dt className="text-slate-400">ETA</dt>
            <dd className="font-semibold tabular-nums">{formatEta(progress?.eta ?? null)}</dd>
          </div>
          <div>
            <dt className="text-slate-400">Downloaded</dt>
            <dd className="font-semibold tabular-nums">
              {formatBytes(progress?.downloaded_bytes ?? null)} /{" "}
              {formatBytes(progress?.total_bytes ?? null)}
            </dd>
          </div>
        </dl>
      )}

      {phase === "complete" ? (
        <div className="space-y-3 text-center">
          <p className="text-sm text-emerald-400">
            Saved as {filename} — your browser download has started.
          </p>
          <div className="flex flex-wrap justify-center gap-2">
            {job.file_id && onEditInEditor && (
              <button
                type="button"
                onClick={() => onEditInEditor(job.file_id!)}
                className="rounded-lg bg-sky-600 px-4 py-2 text-sm font-semibold hover:bg-sky-500"
              >
                Edit in audio editor
              </button>
            )}
            <button
              type="button"
              onClick={onReset}
              className="rounded-lg bg-slate-700 px-4 py-2 text-sm font-semibold hover:bg-slate-600"
            >
              Download another
            </button>
          </div>
        </div>
      ) : (
        <button
          type="button"
          onClick={onReset}
          className="text-sm text-slate-400 underline hover:text-slate-200"
        >
          Cancel
        </button>
      )}
    </div>
  );
}