import { Download, Film, Music2, Video } from "lucide-react";
import { useState } from "react";
import { formatDuration } from "@/lib/format";
import type { FormatOption, Mode, VideoInfo } from "@/lib/types";

function initial(options: FormatOption[]) {
  return (options.find((o) => o.default) ?? options[0])?.format_selector ?? "";
}

export default function VideoInfoCard({
  info,
  onDownload,
  children,
}: {
  info: VideoInfo;
  onDownload: (mode: Mode, selector: string) => void;
  children?: React.ReactNode;
}) {
  const [mode, setMode] = useState<Mode>(
    info.video_options.length ? "video" : "audio",
  );
  const [choices, setChoices] = useState(() => ({
    video: initial(info.video_options),
    audio: initial(info.audio_options),
  }));
  const video = mode === "video";
  return (
    <section className="panel">
      <div className="preview">
        <div className="thumb">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          {info.thumbnail ? <img src={info.thumbnail} alt="" /> : <Film />}
          {info.duration != null && (
            <small>{formatDuration(info.duration)}</small>
          )}
        </div>
        <div>
          <h2>{info.title || "Untitled"}</h2>
          <p>{info.channel}</p>
        </div>
      </div>
      {children || (
        <>
          <div className="tabs">
            <button
              disabled={!info.video_options.length}
              aria-pressed={video}
              onClick={() => setMode("video")}
            >
              <Video />
              Video · MP4
            </button>
            <button
              disabled={!info.audio_options.length}
              aria-pressed={!video}
              onClick={() => setMode("audio")}
            >
              <Music2 />
              Audio · MP3
            </button>
          </div>
          <div className="actions">
            <select
              aria-label={video ? "Video resolution" : "Audio bitrate"}
              value={choices[mode]}
              onChange={(e) =>
                setChoices({ ...choices, [mode]: e.target.value })
              }
            >
              {(video ? info.video_options : info.audio_options).map((o) => (
                <option key={o.format_selector} value={o.format_selector}>
                  {o.label}
                  {video && o.default ? " · Best quality" : ""}
                </option>
              ))}
            </select>
            <button
              className="primary"
              disabled={!choices[mode]}
              onClick={() => onDownload(mode, choices[mode])}
            >
              <Download />
              Download {video ? "MP4" : "MP3"}
            </button>
          </div>
        </>
      )}
    </section>
  );
}
