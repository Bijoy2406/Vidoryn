import { Download, Film, Music2, Video } from "lucide-react";
import { useState } from "react";
import { formatBytes, formatDuration } from "@/lib/format";
import type { FormatOption, Mode, VideoInfo } from "@/lib/types";

function details(o: FormatOption) {
  const size = o.file_size || o.estimated_file_size;
  return [
    o.width && o.height ? `${o.width} × ${o.height}` : null,
    o.fps && `${Number(o.fps.toFixed(2))} fps`,
    o.video_codec,
    o.dynamic_range,
    o.audio_codec,
    o.language,
    o.note,
    o.combination === "video" && "No audio",
    o.bitrate && `${Math.round(o.bitrate)} kbps`,
    size && (o.file_size ? "" : "≈ ") + formatBytes(size),
  ]
    .filter(Boolean)
    .join(" · ");
}

export default function VideoInfoCard({
  info,
  onDownload,
  children,
}: {
  info: VideoInfo;
  onDownload: (mode: Mode, token: string, stream: boolean) => void;
  children?: React.ReactNode;
}) {
  const [mode, setMode] = useState<Mode>(
    info.available_capabilities.video ? "video" : "audio",
  );
  const [choices, setChoices] = useState(info.recommended_quality);
  const video = mode === "video";
  const options = video ? info.video_options : info.audio_options;
  const selected =
    options.find((o) => o.format_token === choices[mode]) ?? options[0];
  const [stream, setStream] = useState({ video: true, audio: false });
  const [hideImage, setHideImage] = useState(false);
  return (
    <section className="panel">
      <div className="preview">
        <div className="thumb">
          {info.thumbnail && !hideImage ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={info.thumbnail}
              alt=""
              referrerPolicy="no-referrer"
              onError={() => setHideImage(true)}
            />
          ) : (
            <Film />
          )}
          {info.duration != null && (
            <small>{formatDuration(info.duration)}</small>
          )}
        </div>
        <div>
          <div className="source">
            <span>
              {info.extractor === "Generic"
                ? "Direct media"
                : info.platform + " detected"}
            </span>
            {info.domain}
          </div>
          <h2>{info.title}</h2>
          {info.creator && <p>{info.creator}</p>}
        </div>
      </div>
      {children || (
        <>
          <div className="tabs">
            <button
              disabled={!info.available_capabilities.video}
              aria-pressed={video}
              onClick={() => setMode("video")}
            >
              <Video /> Video
            </button>
            <button
              disabled={!info.available_capabilities.audio}
              aria-pressed={!video}
              onClick={() => setMode("audio")}
            >
              <Music2 /> Audio
            </button>
          </div>
          <div className="actions">
            <select
              aria-label={video ? "Video quality" : "Audio format"}
              value={selected.format_token}
              onChange={(e) =>
                setChoices({ ...choices, [mode]: e.target.value })
              }
            >
              {options.map((o) => (
                <option key={o.format_token} value={o.format_token}>
                  {o.label}
                  {o.output === "original" && " · " + o.container.toUpperCase()}
                  {o.lossy ? " (lossy)" : ""}
                  {details(o) && " · " + details(o)}
                </option>
              ))}
            </select>
            <button
              className="primary"
              onClick={() =>
                onDownload(
                  mode,
                  selected.format_token,
                  selected.streamable && stream[mode],
                )
              }
            >
              <Download /> Download {selected.container.toUpperCase()}
            </button>
          </div>
          {selected.streamable && (
            <label className="download-preference">
              <input
                type="checkbox"
                checked={stream[mode]}
                onChange={(event) => setStream({ ...stream, [mode]: event.target.checked })}
              />
              Stream directly and track progress in browser downloads
            </label>
          )}
          <div aria-live="polite">
            {details(selected) && <p>Source · {details(selected)}</p>}
            {selected.lossy && (
              <p className="warning">
                {selected.output === "compatible"
                  ? "Compatibility mode converts incompatible streams to H.264 or AAC. HDR may change."
                  : selected.output === "mp3"
                    ? "MP3 uses high-quality variable bitrate."
                    : "This format requires audio conversion."}{" "}
                Conversion can reduce quality.
              </p>
            )}
          </div>
        </>
      )}
    </section>
  );
}
