const DASH = "—";

export function formatSpeed(bytesPerSecond: number | null): string {
  if (bytesPerSecond === null) return DASH;
  return `${(bytesPerSecond / 1024 / 1024).toFixed(2)} MB/s`;
}

export function formatEta(seconds: number | null): string {
  if (seconds === null) return DASH;
  const minutes = Math.floor(seconds / 60);
  const secs = Math.round(seconds % 60);
  return `${minutes}:${String(secs).padStart(2, "0")}`;
}

export function formatBytes(bytes: number | null): string {
  if (bytes === null) return DASH;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function formatDuration(seconds: number | null): string {
  if (seconds === null) return DASH;
  const minutes = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${minutes}:${String(secs).padStart(2, "0")}`;
}