# PRD: AmbilVideo (Multi-Platform Video Downloader)

## 1. Ringkasan Produk
Website sederhana untuk mengunduh video dan audio dari URL publik Instagram, YouTube, TikTok, serta platform lain yang didukung `yt-dlp`. Pengunjung dapat langsung menempelkan tautan dan mengunduh tanpa membuat akun. Fitur login bersifat opsional untuk menyimpan riwayat unduhan dan preferensi format lintas perangkat.

## 2. Tujuan & Prinsip Desain
- **Zero-friction untuk tamu:** Halaman utama langsung menampilkan kolom URL dan tombol unduh tanpa paywall atau gerbang login.
- **Sederhana dan fokus:** Satu tugas utama per layar (tempel URL, pilih format, unduh).
- **Jujur terhadap batasan:** Tidak ada klaim kecepatan palsu, statistik buatan, atau testimoni fiktif. Status error ditampilkan dengan penyebab dan langkah lanjut yang jelas.
- **Responsif dan aksesibel:** Nyaman di ponsel maupun desktop, target sentuh minimal 44px, navigasi keyboard penuh, kontras WCAG AA.

## 3. Target Pengguna
1. **Pengguna tamu (utama):** Ingin mengunduh satu video cepat dari Instagram Reels, TikTok, atau YouTube tanpa registrasi.
2. **Pengguna terdaftar (opsional):** Ingin menyimpan riwayat tautan yang pernah diunduh dan mengatur format bawaan (misalnya selalu pilih MP4 1080p atau audio saja).

## 4. Fitur Utama

### 4.1 Pengunduhan Tanpa Login (Wajib Ada)
- Input URL tunggal dengan deteksi otomatis platform (Instagram, YouTube, TikTok, Lainnya) dan tombol tempel cepat dari clipboard.
- Validasi URL sisi klien dan server sebelum memproses permintaan.
- Preview metadata video: thumbnail (rasio dan ukuran eksplisit), judul, nama kreator, durasi.
- Pilihan format unduhan yang benar-benar tersedia dari sumber (contoh: MP4 Video + Audio, MP4 Video Resolusi Tertinggi, Audio M4A/MP3).
- Empat status UI eksplisit:
  - **Empty:** Panduan singkat platform yang didukung dan riwayat lokal terakhir (jika ada).
  - **Loading:** Teks status progres ekstraksi beserta tombol batal.
  - **Result:** Kartu preview + daftar opsi unduh siap klik.
  - **Error:** Pesan penyebab spesifik (tautan privat, format tidak tersedia, pembatasan IP server) dan tombol coba lagi.

### 4.2 Fitur Login Opsional
- Tombol "Masuk" di header atas yang tidak menghalangi alur utama.
- Pengunjung tetap bisa mengunduh sepuasnya tanpa login.
- Keuntungan saat login:
  - Riwayat unduhan tersinkronisasi per akun (halaman `/riwayat` atau panel riwayat).
  - Preferensi kualitas bawaan tersimpan per akun.
- Mekanisme Auth (opsi implementasi):
  - **Opsi A (Direkomendasikan): Clerk (Vercel Marketplace)** untuk autentikasi siap pakai tanpa mengelola server DB auth terpisah.
  - **Opsi B: Better Auth + Neon Postgres** jika ingin seluruh data akun dan riwayat berada di database Postgres sendiri.

## 5. Alur Pengguna
1. Pengguna membuka `/` -> kursor fokus ke input URL.
2. Pengguna menempelkan tautan Instagram, YouTube, atau TikTok -> klik "Ambil Video".
3. Sistem memanggil endpoint ekstraksi -> menampilkan status loading.
4. Sistem menampilkan thumbnail, judul, durasi, dan daftar tombol unduh per format.
5. Pengguna klik format yang diinginkan -> browser mengunduh file (unduhan langsung atau streaming melalui proxy server bila CDN mewajibkan header khusus).
6. (Opsional) Pengguna klik "Masuk" untuk menyinkronkan riwayat unduhan ke akunnya.

## 6. Arsitektur Teknis (Siap Vercel)
- **Frontend & Web App:** Next.js 16 (App Router, TypeScript, Tailwind CSS) berjalan di Node.js 26 LTS (Fluid Compute).
- **Backend Ekstraksi Video:** Python Serverless Function (`api/extract.py` dan `api/download.py`) dengan `yt-dlp` pada runtime Python 3.12+ Vercel (batas bundel 500 MB, timeout 300 detik di Hobby).
- **Streaming Unduhan:** Endpoint `/api/download` menggunakan streaming response agar tidak terkena batas payload 4.5 MB Vercel Functions saat meneruskan video dari CDN yang memblokir hotlink langsung.
- **Konfigurasi Fleksibel:** Mendukung environment variable opsional (`EXTRACTOR_API_URL` atau `YTDLP_PROXY`) bila suatu saat ingin mengalihkan ekstraksi YouTube/Instagram ke worker eksternal untuk menghindari blokir IP datacenter.

## 7. Risiko & Batasan Teknis
- **Blokir IP Datacenter:** YouTube dan Instagram terkadang memblokir atau meminta verifikasi bot pada IP cloud seperti Vercel. Aplikasi harus menampilkan error yang jujur jika platform menolak permintaan, bukan error generik.
- **Video Privat / DRM:** Konten privat, berbayar, atau terenkripsi DRM tidak didukung dan akan ditolak secara eksplisit.
- **Penggabungan Video+Audio Resolusi Tinggi:** Tanpa `ffmpeg`, `yt-dlp` memilih format progresif (sudah tergabung video+audio) atau menyediakan unduhan audio terpisah. Penggabungan stream terpisah (mis. 4K DASH) berada di luar cakupan MVP tanpa container/FFmpeg.

## 8. Kriteria Selesai (MVP)
- [ ] PRD disetujui.
- [ ] Aplikasi Next.js + Python extractor berjalan lokal dan lolos `npm run build`.
- [ ] UI bebas AI slop dan lolos seluruh item Delivery Gate (`antislop` mode DURING).
- [ ] Kode dipush ke repository GitHub baru di akun `Nashipadang`.
- [ ] Proyek terhubung dan terdeploy ke Vercel (`nakulabintang321-1041`) dengan URL produksi aktif.
