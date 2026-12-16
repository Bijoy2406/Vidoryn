import { CheckCircle2, Gauge, HardDrive, Timer, X } from "lucide-react";
import { formatBytes, formatDuration, formatSpeed } from "@/lib/format";
import type { JobState } from "@/lib/types";

export default function DownloadProgress({
  job,
  onReset,
}: {
  job: JobState;
  onReset: () => void;
}) {
  const { phase, progress: p } = job;
  if (phase === "streaming") {
    return (
      <div className="transfer">
        <strong role="status">Sent to browser downloads</strong>
        <p>{job.filename}</p>
        <p>Use your browser’s downloads to track the transfer or cancel it.</p>
        <button className="primary" onClick={onReset}>
          Back to formats
        </button>
      </div>
    );
  }
  const done = phase === "complete";
  const label = {
    starting: "Preparing download…",
    downloading:
      job.stream === "audio" ? "Downloading audio" : "Downloading video",
    merging: job.mode === "audio" ? "Extracting audio…" : "Packaging video…",
    converting: "Converting media…",
    complete: "Ready for your browser",
  }[phase];
  const percent = done
    ? 100
    : p?.percent == null
      ? undefined
      : Math.min(100, p.percent);
  return (
    <div className="transfer">
      <div className="line">
        <strong role="status">
          {done && <CheckCircle2 />}
          {label}
        </strong>
        <b>{percent != null && (p?.estimated ? "≈ " : "") + percent + "%"}</b>
      </div>
      <div
        className="track"
        role="progressbar"
        aria-label={label}
        aria-valuenow={percent}
      >
        <div
          className={percent == null ? "scan" : ""}
          style={{ width: percent == null ? "35%" : percent + "%" }}
        />
      </div>
      {p && (
        <dl>
          <div>
            <dt>
              <HardDrive />
              Transferred
            </dt>
            <dd>
              {formatBytes(p.downloaded_bytes)}
              {p.total_bytes != null && (
                <>
                  {" "}
                  / {p.estimated ? "≈" : ""}
                  {formatBytes(p.total_bytes)}
                </>
              )}
            </dd>
          </div>
          <div>
            <dt>
              <Gauge />
              Speed
            </dt>
            <dd>{formatSpeed(p.speed)}</dd>
          </div>
          <div>
            <dt>
              <Timer />
              Stream ETA
            </dt>
            <dd>{formatDuration(p.eta)}</dd>
          </div>
        </dl>
      )}
      {done ? (
        <>
          <p>
            {job.filename} · {formatBytes(job.size ?? null)}
          </p>
          <p>Check your browser’s downloads for the file transfer.</p>
          <button className="primary" onClick={onReset}>
            Download another
          </button>
        </>
      ) : (
        <button onClick={onReset}>
          <X />
          Cancel download
        </button>
      )}
    </div>
  );
}
