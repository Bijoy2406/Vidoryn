import type { Metadata } from "next";
import "@fontsource-variable/inter";
import "./flux.css";

export const metadata: Metadata = {
  title: "Flux — YouTube Downloader",
  description:
    "Choose your video quality or extract MP3 audio with live transfer stats.",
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
