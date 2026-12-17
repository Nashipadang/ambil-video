import Link from "next/link";
import { SignIn } from "@clerk/nextjs";
import { BrandMark } from "@/components/BrandMark";
import { isClerkClientEnabled } from "@/lib/auth-config";

export default function SignInPage() {
  return (
    <div className="min-h-screen flex flex-col bg-[var(--bg)] text-[var(--ink)]">
      <header className="border-b border-[var(--border)] bg-[var(--surface)]">
        <div className="mx-auto max-w-4xl px-4 sm:px-6 h-16 flex items-center justify-between">
          <Link
            href="/"
            className="inline-flex items-center gap-2.5 text-lg font-bold tracking-tight hover:opacity-80 transition-opacity"
          >
            <BrandMark />
            <span>AmbilVideo</span>
          </Link>
          <Link
            href="/"
            className="inline-flex items-center min-h-[44px] px-4 text-sm font-medium border border-[var(--border)] rounded-lg hover:bg-[var(--bg)] transition-colors"
          >
            Kembali ke Pengunduh
          </Link>
        </div>
      </header>

      <main className="flex-1 flex items-center justify-center px-4 py-12">
        {isClerkClientEnabled ? (
          <SignIn
            path="/sign-in"
            routing="path"
            signUpUrl="/sign-up"
            fallbackRedirectUrl="/"
          />
        ) : (
          <section className="w-full max-w-md border border-[var(--border)] bg-[var(--surface)] rounded-xl p-6 space-y-4">
            <h1 className="text-xl font-bold">Login Akun Belum Terhubung</h1>
            <p className="text-sm text-[var(--muted)] leading-relaxed">
              Aplikasi tetap bisa dipakai penuh tanpa login untuk mengunduh video
              Instagram, YouTube, dan TikTok. Untuk mengaktifkan login lintas
              perangkat, pasang integrasi Clerk di Vercel Marketplace lalu
              deploy ulang.
            </p>
            <div className="pt-2 flex flex-wrap gap-3">
              <Link
                href="/"
                className="inline-flex items-center justify-center min-h-[44px] px-5 rounded-lg text-sm font-semibold bg-[var(--accent)] text-[var(--accent-ink)] hover:bg-[var(--accent-hover)] transition-colors"
              >
                Lanjut Tanpa Login
              </Link>
            </div>
          </section>
        )}
      </main>
    </div>
  );
}
