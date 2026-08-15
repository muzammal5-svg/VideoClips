import Link from "next/link";
import { Button } from "@/components/ui/Button";
import { Scissors, Zap, Type, Download } from "lucide-react";

const FEATURES = [
  {
    icon: Zap,
    title: "AI-powered clipping",
    desc: "Our LLM scores every segment for virality and picks your best moments automatically.",
  },
  {
    icon: Type,
    title: "Auto captions",
    desc: "Word-level animated captions burned in with multiple style templates.",
  },
  {
    icon: Scissors,
    title: "Smart reframing",
    desc: "Convert horizontal video to 9:16, 1:1, or 4:5 with one click.",
  },
  {
    icon: Download,
    title: "Instant export",
    desc: "Download MP4 clips ready for TikTok, Reels, and YouTube Shorts.",
  },
];

export default function LandingPage() {
  return (
    <main className="flex min-h-screen flex-col">
      {/* Nav */}
      <nav className="flex items-center justify-between px-6 py-4 border-b border-zinc-800/50">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-600">
            <Scissors className="h-4 w-4 text-white" />
          </div>
          <span className="font-bold text-lg tracking-tight">VideoClips AI</span>
        </div>
        <div className="flex items-center gap-3">
          <Link href="/login">
            <Button variant="ghost" size="sm">Sign in</Button>
          </Link>
          <Link href="/register">
            <Button size="sm">Get started free</Button>
          </Link>
        </div>
      </nav>

      {/* Hero */}
      <section className="flex flex-1 flex-col items-center justify-center px-6 py-24 text-center">
        <div className="inline-flex items-center gap-2 rounded-full border border-brand-800 bg-brand-900/30 px-4 py-1.5 text-sm text-brand-300 mb-8">
          <Zap className="h-3.5 w-3.5" />
          Powered by Whisper + GPT-4o
        </div>

        <h1 className="max-w-3xl text-5xl font-extrabold tracking-tight text-white leading-tight">
          Turn long videos into{" "}
          <span className="bg-gradient-to-r from-brand-400 to-violet-400 bg-clip-text text-transparent">
            viral short clips
          </span>{" "}
          in minutes
        </h1>

        <p className="mt-6 max-w-xl text-lg text-zinc-400 leading-relaxed">
          Paste a YouTube link or upload a video. Our AI transcribes it, finds the best moments,
          cuts clips, adds captions, and reframes to vertical — fully automatically.
        </p>

        <div className="mt-10 flex items-center gap-4">
          <Link href="/register">
            <Button size="lg">Start clipping for free</Button>
          </Link>
          <Link href="/login">
            <Button variant="secondary" size="lg">Sign in</Button>
          </Link>
        </div>

        {/* Step indicators */}
        <div className="mt-20 flex flex-wrap items-center justify-center gap-4 text-sm text-zinc-500">
          {["Paste YouTube URL", "AI finds best moments", "Download viral clips"].map((step, i) => (
            <div key={step} className="flex items-center gap-4">
              <div className="flex items-center gap-2">
                <span className="flex h-6 w-6 items-center justify-center rounded-full bg-brand-600/20 text-brand-400 text-xs font-bold">
                  {i + 1}
                </span>
                <span>{step}</span>
              </div>
              {i < 2 && <span className="text-zinc-700">→</span>}
            </div>
          ))}
        </div>
      </section>

      {/* Features */}
      <section className="border-t border-zinc-800/50 px-6 py-20">
        <div className="mx-auto max-w-5xl">
          <h2 className="text-center text-3xl font-bold text-white mb-12">
            Everything you need to go viral
          </h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-6">
            {FEATURES.map(({ icon: Icon, title, desc }) => (
              <div key={title} className="flex flex-col gap-3 rounded-2xl border border-zinc-800 bg-zinc-900/50 p-6">
                <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-600/15">
                  <Icon className="h-5 w-5 text-brand-400" />
                </div>
                <h3 className="font-semibold text-zinc-100">{title}</h3>
                <p className="text-sm text-zinc-500 leading-relaxed">{desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="border-t border-zinc-800/50 px-6 py-8 text-center text-sm text-zinc-600">
        © {new Date().getFullYear()} VideoClips AI. Built with Next.js, FastAPI, Whisper & FFmpeg.
      </footer>
    </main>
  );
}
