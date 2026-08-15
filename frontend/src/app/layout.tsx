import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "VideoClips AI — Turn Long Videos into Viral Clips",
  description:
    "Automatically clip, caption, and reframe your long-form videos into short viral content for TikTok, Reels, and YouTube Shorts.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-zinc-950 text-zinc-100">{children}</body>
    </html>
  );
}
