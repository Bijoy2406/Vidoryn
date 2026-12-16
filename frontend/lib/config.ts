export const BACKEND_URL = (
  process.env.NEXT_PUBLIC_BACKEND_URL ??
  (process.env.NODE_ENV === "development" ? "http://localhost:8000" : "")
).replace(/\/+$/, "");

export function downloadSocketUrl() {
  const url = new URL(
    "/api/ws/download",
    BACKEND_URL || window.location.origin,
  );
  url.protocol =
    url.protocol === "https:" || location.protocol === "https:"
      ? "wss:"
      : "ws:";
  return url.toString();
}
