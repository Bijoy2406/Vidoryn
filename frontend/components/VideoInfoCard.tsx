"use client";

import { useState } from "react";
import { formatDuration } from "@/lib/format";
import type { FormatOption, Mode, VideoInfo } from "@/lib/types";

function defaultSelector(options: FormatOption[]): string {
  return (options.find((o) => o.default) ?? options[0])?.format_selector ?? "";
}

export default function VideoInfoCard({
  info,
  onDownload,
  onEditInEditor,
}: {
  info: VideoInfo;
  onDownload: (mode: Mode, formatSelector: string) => void;
  onEditInEditor?: () => void;
}) {

  const [mode, setMode] = useState<Mode>("video");
  const [selector, setSelector] = useState(() => defaultSelector(info.video_options));

  const options = mode === "video" ? info.video_options : info.audio_options;

  function switchMode(next: Mode) {
    setMode(next);
    setSelector(defaultSelector(next === "video" ? info.video_options : info.audio_options));
  }

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900 p-6 space-y-4">
      <div className="flex gap-4">
        {info.thumbnail && (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={info.thumbnail}
            alt=""
            className="h-24 w-40 rounded-lg object-cover"
          />
        )}
        <div className="min-w-0">
          <h2 className="font-semibold leading-snug break-words">{info.title ?? "Untitled"}</h2>
          <p className="mt-1 text-sm text-slate-400">Duration: {formatDuration(info.duration)}</p>
        </div>
      </div>

      <div className="flex rounded-lg border border-slate-700 p-1 text-sm font-medium">
        {(["video", "audio"] as const).map((m) => (
          <button
            key={m}
            type="button"
            onClick={() => switchMode(m)}
            className={`flex-1 rounded-md px-3 py-2 ${
              mode === m ? "bg-sky-600" : "text-slate-400 hover:text-slate-200"
            }`}
          >
            {m === "video" ? "Video" : "Audio only (MP3)"}
          </button>
        ))}
      </div>

      <div className="flex gap-2">
        <select
          value={selector}
          onChange={(event) => setSelector(event.target.value)}
          className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
        >
          {options.map((option) => (
            <option key={option.format_selector} value={option.format_selector}>
              {option.label}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={() => onDownload(mode, selector)}
          disabled={!selector}
          className="rounded-lg bg-emerald-600 px-5 py-2 text-sm font-semibold hover:bg-emerald-500 disabled:opacity-50"
        >
          Download
        </button>
      </div>
    </div>
  );
}