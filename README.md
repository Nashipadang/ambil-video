# AmbilVideo

Website sederhana untuk mengunduh video dan audio publik dari Instagram, YouTube, TikTok, serta platform lain yang didukung `yt-dlp`. Dapat dipakai langsung tanpa login, dengan opsi masuk akun (Clerk) untuk sinkronisasi riwayat unduhan.

## Menjalankan Secara Lokal

1. Pasang dependensi Node.js dan Python:
   ```bash
   npm install
   pip install -r requirements.txt
   ```
2. Jalankan server ekstraktor Python lokal dan aplikasi Next.js di dua terminal:
   ```bash
   python scripts/dev_api.py
   npm run dev
   ```
3. (Opsional) Tambahkan `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` dan `CLERK_SECRET_KEY` di `.env.local` untuk mengaktifkan autentikasi Clerk.

## Deploy ke Vercel

Proyek ini menggunakan Next.js App Router untuk frontend dan Python Serverless Functions (`api/extract.py`, `api/download.py`) untuk ekstraksi dan streaming video.
