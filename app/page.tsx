import { AuthControls } from "@/components/AuthControls";
import { BrandMark } from "@/components/BrandMark";
import { ThemeToggle } from "@/components/ThemeToggle";
import { VideoDownloader } from "@/components/VideoDownloader";

export default function HomePage() {
  return (
    <div className="min-h-screen flex flex-col">
      <header className="border-b border-[var(--border)] bg-[var(--surface)]">
        <div className="mx-auto max-w-4xl px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
          <div className="flex items-center gap-6">
            <a
              href="#unduh"
              className="inline-flex items-center gap-2.5 text-lg font-bold tracking-tight hover:opacity-80 transition-opacity"
            >
              <BrandMark />
              <span>AmbilVideo</span>
            </a>
            <nav aria-label="Navigasi utama" className="hidden sm:flex items-center gap-4">
              <a
                href="#unduh"
                className="text-sm font-medium text-[var(--muted)] hover:text-[var(--ink)] py-2 transition-colors"
              >
                Unduh
              </a>
              <a
                href="#riwayat"
                className="text-sm font-medium text-[var(--muted)] hover:text-[var(--ink)] py-2 transition-colors"
              >
                Riwayat
              </a>
            </nav>
          </div>

          <div className="flex items-center gap-2">
            <ThemeToggle />
            <AuthControls />
          </div>
        </div>
      </header>

      <main className="flex-1 mx-auto w-full max-w-4xl px-4 sm:px-6 py-8 sm:py-12 space-y-8">
        <section className="space-y-2.5">
          <h1 className="text-2xl sm:text-3xl font-bold tracking-tight leading-snug text-balance">
            Unduh video dari Instagram, YouTube, dan TikTok.
          </h1>
          <p className="text-sm sm:text-base text-[var(--muted)] leading-relaxed max-w-2xl">
            Tempel tautan video publik lalu pilih resolusi hingga 1080p, tanpa
            perlu login.
          </p>
        </section>

        <VideoDownloader />
      </main>

      <footer className="border-t border-[var(--border)] bg-[var(--surface)]">
        <div className="mx-auto max-w-4xl px-4 sm:px-6 py-4 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-2 text-xs text-[var(--muted)]">
          <p className="font-semibold text-[var(--ink)]">AmbilVideo</p>
          <p>Khusus tautan video publik tanpa enkripsi DRM.</p>
        </div>
      </footer>
    </div>
  );
}
