export function formatBytes(bytes: number | null): string {
  if (bytes == null) return "—";
  const unit = Math.min(
    4,
    Math.floor(Math.log(Math.max(1, bytes)) / Math.log(1024)),
  );
  return `${(bytes / 1024 ** unit).toFixed(unit ? 1 : 0)} ${["B", "KB", "MB", "GB", "TB"][unit]}`;
}

export function formatSpeed(speed: number | null) {
  return speed == null ? "—" : formatBytes(speed) + "/s";
}

export function formatDuration(seconds: number | null): string {
  if (seconds == null) return "—";
  const time = Math.max(0, Math.round(seconds));
  const hours = Math.floor(time / 3600);
  const minutes = String(Math.floor(time / 60) % 60).padStart(
    hours ? 2 : 1,
    "0",
  );
  return (
    (hours ? hours + ":" : "") +
    minutes +
    ":" +
    String(time % 60).padStart(2, "0")
  );
}
