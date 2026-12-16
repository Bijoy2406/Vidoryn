import type { Metadata } from "next";
import "@fontsource-variable/inter";
import "./flux.css";

export const metadata: Metadata = {
  icons: { icon: "/clipharbor.png" },
  title: "ClipHarbor — Video & Audio Downloader",
  description:
    "Save original video and audio or choose a compatible format, with live transfer stats.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
