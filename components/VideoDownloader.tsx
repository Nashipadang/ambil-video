"use client";

import Image from "next/image";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useAuth } from "@clerk/nextjs";
import { isClerkClientEnabled } from "@/lib/auth-config";
import { getClientFFmpeg } from "@/lib/client-muxer";
import type {
  ExtractedVideo,
  HistoryEntry,
  PlatformName,
  PreferredType,
  VideoFormatOption,
} from "@/lib/types";

const LOCAL_HISTORY_KEY = "ambilvideo:history:v1";
const LOCAL_PREF_KEY = "ambilvideo:pref:v1";
const LOCAL_STORE_EVENT = "ambilvideo:local-store";
const MAX_LOCAL_HISTORY = 15;
const EMPTY_HISTORY: HistoryEntry[] = [];
const INVIDIOUS_CLIENT_BASE = "https://yt.chocolatemoo53.com";
const INVIDIOUS_COMPANIONS = [
  "https://yt-comp3.chocolatemoo53.com",
  "https://yt-comp1.chocolatemoo53.com",
];

type RequestState =
  | { status: "idle" }
  | { status: "loading"; platform: PlatformName }
  | { status: "error"; message: string }
  | { status: "ready"; video: ExtractedVideo };

let cachedRawHistory: string | null = null;
let cachedParsedHistory: HistoryEntry[] = EMPTY_HISTORY;

function subscribeLocalStore(callback: () => void) {
  window.addEventListener(LOCAL_STORE_EVENT, callback);
  window.addEventListener("storage", callback);
  return () => {
    window.removeEventListener(LOCAL_STORE_EVENT, callback);
    window.removeEventListener("storage", callback);
  };
}

function getLocalHistorySnapshot(): HistoryEntry[] {
  try {
    const raw = localStorage.getItem(LOCAL_HISTORY_KEY);
    if (raw === cachedRawHistory) {
      return cachedParsedHistory;
    }
    cachedRawHistory = raw;
    if (!raw) {
      cachedParsedHistory = EMPTY_HISTORY;
      return cachedParsedHistory;
    }
    const parsed = JSON.parse(raw) as HistoryEntry[];
    cachedParsedHistory = Array.isArray(parsed) ? parsed : EMPTY_HISTORY;
    return cachedParsedHistory;
  } catch {
    return EMPTY_HISTORY;
  }
}

function getServerHistorySnapshot(): HistoryEntry[] {
  return EMPTY_HISTORY;
}

function getLocalPrefSnapshot(): PreferredType {
  try {
    return localStorage.getItem(LOCAL_PREF_KEY) === "audio" ? "audio" : "video";
  } catch {
    return "video";
  }
}

function getServerPrefSnapshot(): PreferredType {
  return "video";
}

function createEntryMeta(): { id: string; savedAt: string } {
  const id =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Math.random().toString(36).slice(2)}-${new Date().getTime()}`;
  return {
    id,
    savedAt: new Date().toISOString(),
  };
}

function detectPlatformFromUrl(input: string): PlatformName | null {
  const trimmed = input.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(
      trimmed.startsWith("http://") || trimmed.startsWith("https://")
        ? trimmed
        : `https://${trimmed}`
    );
    const host = parsed.hostname.toLowerCase();
    if (host.includes("youtube.com") || host.includes("youtu.be")) {
      return "YouTube";
    }
    if (host.includes("instagram.com") || host.includes("instagr.am")) {
      return "Instagram";
    }
    if (host.includes("tiktok.com")) {
      return "TikTok";
    }
    if (host.includes("x.com") || host.includes("twitter.com")) {
      return "X";
    }
    if (host.includes("facebook.com") || host.includes("fb.watch")) {
      return "Facebook";
    }
    return "Web";
  } catch {
    return null;
  }
}

function extractYouTubeId(input: string): string | null {
  try {
    const parsed = new URL(
      input.startsWith("http://") || input.startsWith("https://")
        ? input
        : `https://${input}`
    );
    const host = parsed.hostname.toLowerCase();
    if (host.includes("youtu.be")) {
      const id = parsed.pathname.replace(/^\/+/, "").split("/")[0];
      return /^[A-Za-z0-9_-]{11}$/.test(id) ? id : null;
    }
    if (
      host.includes("youtube.com") ||
      host.includes("youtube-nocookie.com")
    ) {
      const v = parsed.searchParams.get("v");
      if (v && /^[A-Za-z0-9_-]{11}$/.test(v)) return v;
      const m = parsed.pathname.match(
        /^\/(?:shorts|embed|live|v)\/([A-Za-z0-9_-]{11})/
      );
      return m ? m[1] : null;
    }
    return null;
  } catch {
    return null;
  }
}

function formatDurationSeconds(seconds: unknown): string {
  if (typeof seconds !== "number" || !Number.isFinite(seconds) || seconds <= 0) {
    return "";
  }
  const total = Math.floor(seconds);
  const hrs = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  return hrs > 0 ? `${hrs}:${pad(mins)}:${pad(secs)}` : `${mins}:${pad(secs)}`;
}

function formatBytes(bytes: number | null): string {
  if (!bytes || bytes <= 0) return "";
  const mb = bytes / (1024 * 1024);
  if (mb >= 1) return `${mb.toFixed(1)} MB`;
  const kb = bytes / 1024;
  return `${Math.round(kb)} KB`;
}

function formatTimestamp(iso: string): string {
  try {
    return new Intl.DateTimeFormat("id-ID", {
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date(iso));
  } catch {
    return "";
  }
}

function sanitizeClientFilename(title: string, ext: string): string {
  const clean = title
    .replace(/[\\/:*?"<>|\r\n]+/g, "")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 80)
    .replace(/[. ]+$/, "");
  return `${clean || "ambilvideo"}.${ext || "mp4"}`;
}

interface InvidiousFormat {
  itag?: string | number;
  type?: string;
  container?: string;
  qualityLabel?: string;
  size?: string;
  clen?: string | number;
  bitrate?: string | number;
  url?: string;
}

interface InvidiousVideoPayload {
  title?: string;
  author?: string;
  lengthSeconds?: number;
  videoThumbnails?: Array<{ quality?: string; url?: string }>;
  adaptiveFormats?: InvidiousFormat[];
  formatStreams?: InvidiousFormat[];
}

async function extractYouTubeClientFallback(
  videoId: string,
  signal: AbortSignal
): Promise<ExtractedVideo | null> {
  try {
    const resp = await fetch(
      `${INVIDIOUS_CLIENT_BASE}/api/v1/videos/${videoId}`,
      {
        method: "GET",
        signal,
      }
    );
    if (!resp.ok) return null;
    const data = (await resp.json()) as InvidiousVideoPayload;
    const adaptive = Array.isArray(data.adaptiveFormats)
      ? data.adaptiveFormats
      : [];
    const streams = Array.isArray(data.formatStreams) ? data.formatStreams : [];
    if (adaptive.length === 0 && streams.length === 0) return null;

    const audioCandidates: Array<VideoFormatOption & { abr: number }> = [];
    let bestAudioSize = 0;
    let bestAudioFallback = "";

    for (const fmt of adaptive) {
      const mime = String(fmt.type || "").toLowerCase();
      const container = String(fmt.container || "").toLowerCase();
      const url = String(fmt.url || "");
      const itag = String(fmt.itag || "");
      if (!mime.startsWith("audio/") || !url.startsWith("https://") || !itag) {
        continue;
      }
      if (!["m4a", "mp4", "webm"].includes(container)) continue;

      const ext = container === "mp4" ? "m4a" : container;
      const clen = Number(fmt.clen || 0) || null;
      const abr = Math.round(Number(fmt.bitrate || 0) / 1000);
      const localUrl = `${INVIDIOUS_COMPANIONS[0]}/companion/latest_version?id=${videoId}&itag=${itag}&local=true`;
      if (ext === "m4a" && (clen || 0) > bestAudioSize) {
        bestAudioSize = clen || 0;
        bestAudioFallback = localUrl;
      }
      audioCandidates.push({
        formatId: `extdirect:${itag}`,
        label:
          abr > 0
            ? `Audio ${ext.toUpperCase()} ${abr} kbps`
            : `Audio ${ext.toUpperCase()}`,
        ext,
        type: "audio",
        resolution: 0,
        abr,
        filesize: clen,
        needsMux: false,
        isPrimary: false,
        fallbackUrl: localUrl,
      });
    }

    if (!bestAudioFallback && audioCandidates.length > 0) {
      bestAudioFallback = audioCandidates[0].fallbackUrl || "";
    }

    const videoByRes = new Map<
      number,
      VideoFormatOption & { _score: number }
    >();

    for (const fmt of adaptive) {
      const mime = String(fmt.type || "").toLowerCase();
      const container = String(fmt.container || "").toLowerCase();
      const url = String(fmt.url || "");
      const itag = String(fmt.itag || "");
      if (
        !mime.startsWith("video/") ||
        !url.startsWith("https://") ||
        !itag ||
        !bestAudioFallback
      ) {
        continue;
      }
      if (!["mp4", "webm"].includes(container)) continue;

      const qMatch = String(fmt.qualityLabel || "").match(/(\d{3,4})p/);
      let res = qMatch ? Number(qMatch[1]) : 0;
      if (!res && fmt.size) {
        const parts = String(fmt.size).split("x").map(Number);
        if (parts.length === 2 && parts[0] > 0 && parts[1] > 0) {
          res = Math.min(parts[0], parts[1]);
        }
      }
      if (!res) continue;

      const codecScore = mime.includes("avc1")
        ? 30
        : mime.includes("vp9")
          ? 20
          : 10;
      const clen = Number(fmt.clen || 0);
      const score =
        (container === "mp4" ? 50 : 0) + codecScore + (clen > 0 ? 1 : 0);
      const prev = videoByRes.get(res);
      if (prev && prev._score >= score) continue;

      const estSize = clen > 0 ? clen + bestAudioSize : null;
      videoByRes.set(res, {
        _score: score,
        formatId: `extmux:${itag}`,
        label: `Video ${res}p (MP4)`,
        ext: "mp4",
        type: "video",
        resolution: res,
        filesize: estSize,
        needsMux: true,
        isPrimary: false,
        fallbackUrl: `${INVIDIOUS_COMPANIONS[0]}/companion/latest_version?id=${videoId}&itag=${itag}&local=true`,
        aFallbackUrl: bestAudioFallback,
      });
    }

    for (const fmt of streams) {
      const container = String(fmt.container || "mp4").toLowerCase();
      const url = String(fmt.url || "");
      const itag = String(fmt.itag || "");
      if (!url.startsWith("https://") || !itag) continue;
      const qMatch = String(fmt.qualityLabel || "").match(/(\d{3,4})p/);
      const res = qMatch ? Number(qMatch[1]) : 360;
      if (!videoByRes.has(res)) {
        videoByRes.set(res, {
          _score: 10,
          formatId: `extdirect:${itag}`,
          label: `Video ${res}p (${container.toUpperCase()})`,
          ext: container,
          type: "video",
          resolution: res,
          filesize: null,
          needsMux: false,
          isPrimary: false,
          fallbackUrl: `${INVIDIOUS_COMPANIONS[0]}/companion/latest_version?id=${videoId}&itag=${itag}&local=true`,
        });
      }
    }

    const videos = Array.from(videoByRes.values()).sort(
      (a, b) => (b.resolution || 0) - (a.resolution || 0)
    );
    let primaryIdx = videos.findIndex((v) => v.resolution === 1080);
    if (primaryIdx === -1 && videos.length > 0) primaryIdx = 0;
    videos.forEach((v, i) => {
      v.isPrimary = i === primaryIdx;
    });

    const dedupAudio: VideoFormatOption[] = [];
    const seenAudioExt = new Set<string>();
    for (const a of audioCandidates.sort((x, y) => y.abr - x.abr)) {
      if (!seenAudioExt.has(a.ext)) {
        seenAudioExt.add(a.ext);
        dedupAudio.push(a);
      }
      if (dedupAudio.length >= 2) break;
    }

    const formats: VideoFormatOption[] = [
      ...videos.map(({ _score, ...rest }) => {
        void _score;
        return rest;
      }),
      ...dedupAudio,
    ];
    if (formats.length === 0) return null;

    const thumbs = Array.isArray(data.videoThumbnails)
      ? data.videoThumbnails
      : [];
    const bestThumb =
      thumbs.find(
        (t) =>
          t.quality === "maxresdefault" ||
          t.quality === "sddefault" ||
          t.quality === "high"
      )?.url ||
      thumbs[0]?.url ||
      `https://i.ytimg.com/vi/${videoId}/hqdefault.jpg`;

    return {
      title: data.title || "Video YouTube",
      author: data.author || "",
      duration: formatDurationSeconds(data.lengthSeconds),
      thumbnail: bestThumb,
      platform: "YouTube",
      sourceUrl: `https://www.youtube.com/watch?v=${videoId}`,
      formats,
    };
  } catch {
    return null;
  }
}

async function readResponseWithProgress(
  resp: Response,
  onProgress: (loaded: number, total: number) => void
): Promise<Uint8Array> {
  const total = Number(resp.headers.get("Content-Length") || 0);
  if (!resp.body) {
    const buf = new Uint8Array(await resp.arrayBuffer());
    onProgress(buf.byteLength, buf.byteLength);
    return buf;
  }

  const reader = resp.body.getReader();
  const chunks: Uint8Array[] = [];
  let loaded = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    if (value) {
      chunks.push(value);
      loaded += value.byteLength;
      onProgress(loaded, total);
    }
  }

  const merged = new Uint8Array(loaded);
  let offset = 0;
  for (const chunk of chunks) {
    merged.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return merged;
}

async function fetchWithProgress(
  url: string,
  signal: AbortSignal,
  onProgress: (loaded: number, total: number) => void
): Promise<Uint8Array> {
  const candidates = [url];
  for (const host of INVIDIOUS_COMPANIONS.slice(1)) {
    if (url.startsWith(INVIDIOUS_COMPANIONS[0])) {
      candidates.push(url.replace(INVIDIOUS_COMPANIONS[0], host));
    }
  }

  let resp: Response | null = null;
  let lastErr: unknown = null;
  for (const candidate of candidates) {
    try {
      const attempt = await fetch(candidate, { signal });
      if (attempt.ok) {
        resp = attempt;
        break;
      }
      lastErr = new Error(`HTTP ${attempt.status}`);
    } catch (err) {
      if (err instanceof Error && err.name === "AbortError") throw err;
      lastErr = err;
    }
  }
  if (!resp) {
    throw lastErr instanceof Error ? lastErr : new Error("Gagal mengambil stream.");
  }
  return readResponseWithProgress(resp, onProgress);
}

function resolveMimeType(ext: string, headerType: string | null): string {
  const cleanHeader = (headerType || "").split(";")[0].trim().toLowerCase();
  if (
    cleanHeader &&
    !cleanHeader.startsWith("text/") &&
    cleanHeader !== "application/octet-stream" &&
    cleanHeader !== "application/json"
  ) {
    return cleanHeader;
  }
  if (ext === "mp3") return "audio/mpeg";
  if (ext === "m4a") return "audio/mp4";
  if (ext === "webm") return "video/webm";
  if (ext === "ogg" || ext === "opus") return "audio/ogg";
  return ext === "mp4" ? "video/mp4" : "application/octet-stream";
}

function extractFilenameFromDisposition(
  disposition: string | null,
  fallback: string
): string {
  if (!disposition) return fallback;
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8Match?.[1]) {
    try {
      return decodeURIComponent(utf8Match[1]).replace(/[\\/:*?"<>|\r\n]+/g, "") || fallback;
    } catch {
      return fallback;
    }
  }
  const plainMatch = disposition.match(/filename="([^"]+)"/i);
  return plainMatch?.[1]?.replace(/[\\/:*?"<>|\r\n]+/g, "") || fallback;
}

function triggerBrowserDownload(blob: Blob, filename: string) {
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 10000);
}

function buildServerDownloadHref(
  sourceUrl: string,
  fmt: VideoFormatOption
): string {
  const mode = fmt.needsMux ? "mux" : "direct";
  return `/api/download?url=${encodeURIComponent(
    sourceUrl
  )}&formatId=${encodeURIComponent(fmt.formatId)}&mode=${mode}&type=${encodeURIComponent(
    fmt.type
  )}`;
}

function resolvePrimaryFormat(
  formats: VideoFormatOption[],
  preferredType: PreferredType
): VideoFormatOption | undefined {
  if (formats.length === 0) return undefined;
  if (preferredType === "audio") {
    return (
      formats.find((f) => f.type === "audio") ||
      formats.find((f) => f.isPrimary) ||
      formats[0]
    );
  }
  return (
    formats.find((f) => f.isPrimary) ||
    formats.find((f) => f.type === "video" && f.resolution === 1080) ||
    formats.find((f) => f.type === "video") ||
    formats[0]
  );
}

function ClerkSyncBridge({
  onAuthChange,
}: {
  onAuthChange: (signedIn: boolean) => void;
}) {
  const { isSignedIn } = useAuth();
  useEffect(() => {
    onAuthChange(Boolean(isSignedIn));
  }, [isSignedIn, onAuthChange]);
  return null;
}

export function VideoDownloader() {
  const [urlInput, setUrlInput] = useState("");
  const [requestState, setRequestState] = useState<RequestState>({
    status: "idle",
  });
  const localHistory = useSyncExternalStore(
    subscribeLocalStore,
    getLocalHistorySnapshot,
    getServerHistorySnapshot
  );
  const localPref = useSyncExternalStore(
    subscribeLocalStore,
    getLocalPrefSnapshot,
    getServerPrefSnapshot
  );
  const [remoteHistory, setRemoteHistory] = useState<HistoryEntry[] | null>(
    null
  );
  const [remotePref, setRemotePref] = useState<PreferredType | null>(null);
  const [isSignedIn, setIsSignedIn] = useState(false);
  const [clipboardNotice, setClipboardNotice] = useState("");
  const [downloadNotice, setDownloadNotice] = useState("");
  const [downloadError, setDownloadError] = useState("");
  const [clientDownloadId, setClientDownloadId] = useState<string | null>(null);
  const [thumbnailFailed, setThumbnailFailed] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  const dlAbortRef = useRef<AbortController | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const detectedPlatform = detectPlatformFromUrl(urlInput);
  const history =
    isSignedIn && remoteHistory !== null ? remoteHistory : localHistory;
  const preferredType =
    isSignedIn && remotePref !== null ? remotePref : localPref;

  useEffect(() => {
    if (!isClerkClientEnabled || !isSignedIn) return;
    let active = true;
    fetch("/api/history")
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!active || !data || !data.authenticated) return;
        if (Array.isArray(data.items)) {
          setRemoteHistory(data.items);
        }
        if (data.preferredType === "audio" || data.preferredType === "video") {
          setRemotePref(data.preferredType);
        }
      })
      .catch(() => {
        // Keep local state if account history fetch fails.
      });
    return () => {
      active = false;
    };
  }, [isSignedIn]);

  function persistLocalHistory(items: HistoryEntry[]) {
    try {
      localStorage.setItem(LOCAL_HISTORY_KEY, JSON.stringify(items));
      window.dispatchEvent(new Event(LOCAL_STORE_EVENT));
    } catch {
      // Ignore quota errors.
    }
  }

  function handlePreferredTypeChange(nextType: PreferredType) {
    try {
      localStorage.setItem(LOCAL_PREF_KEY, nextType);
      window.dispatchEvent(new Event(LOCAL_STORE_EVENT));
    } catch {
      // Ignore storage errors.
    }
    if (isClerkClientEnabled && isSignedIn) {
      setRemotePref(nextType);
      fetch("/api/history", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ preferredType: nextType }),
      }).catch(() => {});
    }
  }

  async function handlePasteClipboard() {
    setClipboardNotice("");
    try {
      if (!navigator.clipboard || !navigator.clipboard.readText) {
        setClipboardNotice("Tempel manual dengan Ctrl+V di kolom tautan.");
        inputRef.current?.focus();
        return;
      }
      const text = await navigator.clipboard.readText();
      if (!text.trim()) {
        setClipboardNotice("Clipboard masih kosong.");
        return;
      }
      setUrlInput(text.trim());
      inputRef.current?.focus();
    } catch {
      setClipboardNotice("Izin clipboard ditolak. Tempel manual dengan Ctrl+V.");
      inputRef.current?.focus();
    }
  }

  function cancelFetch() {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    setRequestState({ status: "idle" });
  }

  function cancelClientDownload() {
    if (dlAbortRef.current) {
      dlAbortRef.current.abort();
      dlAbortRef.current = null;
    }
    setClientDownloadId(null);
    setDownloadNotice("");
  }

  async function extractVideo(targetUrl: string) {
    const cleanUrl = targetUrl.trim();
    if (!cleanUrl) {
      setRequestState({
        status: "error",
        message:
          "Masukkan tautan video Instagram, YouTube, atau TikTok terlebih dahulu.",
      });
      inputRef.current?.focus();
      return;
    }

    if (!cleanUrl.startsWith("http://") && !cleanUrl.startsWith("https://")) {
      setRequestState({
        status: "error",
        message: "Tautan harus diawali https:// atau http://.",
      });
      inputRef.current?.focus();
      return;
    }

    if (abortRef.current) {
      abortRef.current.abort();
    }
    cancelClientDownload();

    const controller = new AbortController();
    abortRef.current = controller;

    const platform = detectPlatformFromUrl(cleanUrl) || "Web";
    setThumbnailFailed(false);
    setClipboardNotice("");
    setDownloadNotice("");
    setDownloadError("");
    setRequestState({ status: "loading", platform });

    try {
      const response = await fetch("/api/extract", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: cleanUrl }),
        signal: controller.signal,
      });

      const data = (await response.json().catch(() => null)) as
        | (ExtractedVideo & { error?: string })
        | { error?: string }
        | null;

      if (!response.ok || !data || !("formats" in data)) {
        const ytId = extractYouTubeId(cleanUrl);
        if (ytId) {
          const clientData = await extractYouTubeClientFallback(
            ytId,
            controller.signal
          );
          if (clientData) {
            setRequestState({ status: "ready", video: clientData });
            return;
          }
        }
        const message =
          data?.error ||
          "Gagal mengambil detail video. Pastikan tautan video bersifat publik.";
        setRequestState({ status: "error", message });
        return;
      }

      setRequestState({ status: "ready", video: data });
    } catch (err) {
      if (err instanceof Error && err.name === "AbortError") {
        return;
      }
      setRequestState({
        status: "error",
        message: "Koneksi ke server terputus. Periksa jaringan lalu coba lagi.",
      });
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null;
      }
    }
  }

  function handleSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    void extractVideo(urlInput);
  }

  function recordDownload(video: ExtractedVideo, fmt: VideoFormatOption) {
    const meta = createEntryMeta();
    const newEntry: HistoryEntry = {
      id: meta.id,
      title: video.title,
      platform: video.platform,
      sourceUrl: video.sourceUrl,
      formatLabel: fmt.label,
      savedAt: meta.savedAt,
    };

    const nextLocal = [
      newEntry,
      ...history.filter((item) => item.sourceUrl !== newEntry.sourceUrl),
    ].slice(0, MAX_LOCAL_HISTORY);
    persistLocalHistory(nextLocal);

    if (isClerkClientEnabled && isSignedIn) {
      setRemoteHistory(nextLocal);
      fetch("/api/history", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          entry: {
            title: video.title,
            platform: video.platform,
            sourceUrl: video.sourceUrl,
            formatLabel: fmt.label,
          },
          preferredType,
        }),
      })
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => {
          if (data && Array.isArray(data.items)) {
            setRemoteHistory(data.items);
          }
        })
        .catch(() => {});
    }
  }

  async function handleClientFallbackDownload(
    video: ExtractedVideo,
    fmt: VideoFormatOption
  ) {
    if (!fmt.fallbackUrl) return;
    if (dlAbortRef.current) {
      dlAbortRef.current.abort();
    }
    const controller = new AbortController();
    dlAbortRef.current = controller;
    setClientDownloadId(fmt.formatId);
    setDownloadError("");

    try {
      const filename = sanitizeClientFilename(video.title, fmt.ext);

      if (fmt.formatId.startsWith("extdirect:") || !fmt.aFallbackUrl) {
        setDownloadNotice(`Mengunduh ${fmt.label}...`);
        const bytes = await fetchWithProgress(
          fmt.fallbackUrl,
          controller.signal,
          (loaded, total) => {
            if (total > 0) {
              const pct = Math.min(100, Math.round((loaded / total) * 100));
              setDownloadNotice(`Mengunduh ${fmt.label}: ${pct}%`);
            } else {
              setDownloadNotice(
                `Mengunduh ${fmt.label}: ${formatBytes(loaded)}`
              );
            }
          }
        );
        const mime = fmt.type === "audio" ? "audio/mp4" : "video/mp4";
        const copy = new Uint8Array(bytes);
        triggerBrowserDownload(new Blob([copy], { type: mime }), filename);
        recordDownload(video, fmt);
        setDownloadNotice(`Unduhan ${fmt.label} selesai.`);
        return;
      }

      if (fmt.filesize && fmt.filesize > 450 * 1024 * 1024) {
        setDownloadNotice(
          `Ukuran ${fmt.label} (${formatBytes(fmt.filesize)}) sangat besar untuk digabung di memori browser; disarankan pilih 1080p atau 720p jika gagal.`
        );
      }

      setDownloadNotice("Memuat penggabung video di browser...");
      const ffmpeg = await getClientFFmpeg();

      const videoBytes = await fetchWithProgress(
        fmt.fallbackUrl,
        controller.signal,
        (loaded, total) => {
          if (total > 0) {
            const pct = Math.min(100, Math.round((loaded / total) * 100));
            setDownloadNotice(`Mengunduh track video (${fmt.label}): ${pct}%`);
          } else {
            setDownloadNotice(
              `Mengunduh track video (${fmt.label}): ${formatBytes(loaded)}`
            );
          }
        }
      );

      const audioBytes = await fetchWithProgress(
        fmt.aFallbackUrl,
        controller.signal,
        (loaded, total) => {
          if (total > 0) {
            const pct = Math.min(100, Math.round((loaded / total) * 100));
            setDownloadNotice(`Mengunduh track audio: ${pct}%`);
          } else {
            setDownloadNotice(`Mengunduh track audio: ${formatBytes(loaded)}`);
          }
        }
      );

      setDownloadNotice("Menggabungkan video dan audio menjadi MP4...");
      await ffmpeg.writeFile("input_video", videoBytes);
      await ffmpeg.writeFile("input_audio", audioBytes);
      const exitCode = await ffmpeg.exec([
        "-i",
        "input_video",
        "-i",
        "input_audio",
        "-c:v",
        "copy",
        "-c:a",
        "copy",
        "output.mp4",
      ]);

      if (exitCode !== 0) {
        throw new Error("Proses penggabungan video gagal.");
      }

      const outData = await ffmpeg.readFile("output.mp4");
      await ffmpeg.deleteFile("input_video").catch(() => {});
      await ffmpeg.deleteFile("input_audio").catch(() => {});
      await ffmpeg.deleteFile("output.mp4").catch(() => {});

      const rawBytes =
        typeof outData === "string"
          ? new TextEncoder().encode(outData)
          : new Uint8Array(outData);
      triggerBrowserDownload(new Blob([rawBytes], { type: "video/mp4" }), filename);
      recordDownload(video, fmt);
      setDownloadNotice(`Unduhan ${fmt.label} selesai.`);
    } catch (err) {
      if (err instanceof Error && err.name === "AbortError") {
        return;
      }
      setDownloadNotice("");
      setDownloadError(
        `Gagal mengunduh ${fmt.label} di browser. Coba resolusi lebih kecil atau coba lagi.`
      );
    } finally {
      if (dlAbortRef.current === controller) {
        dlAbortRef.current = null;
      }
      setClientDownloadId(null);
    }
  }

  async function handleServerDownload(
    video: ExtractedVideo,
    fmt: VideoFormatOption
  ) {
    if (dlAbortRef.current) {
      dlAbortRef.current.abort();
    }
    const controller = new AbortController();
    dlAbortRef.current = controller;
    setClientDownloadId(fmt.formatId);
    setDownloadError("");
    setDownloadNotice(
      fmt.needsMux
        ? `Menyiapkan ${fmt.label} (menggabungkan video dan audio)...`
        : `Menyiapkan unduhan ${fmt.label}...`
    );

    try {
      const resp = await fetch(buildServerDownloadHref(video.sourceUrl, fmt), {
        method: "GET",
        signal: controller.signal,
      });
      const contentType = (resp.headers.get("Content-Type") || "").toLowerCase();

      if (
        !resp.ok ||
        contentType.startsWith("text/") ||
        contentType.includes("application/json")
      ) {
        const errText = await resp.text().catch(() => "");
        const trimmed = errText.trim();
        const message =
          trimmed && !trimmed.startsWith("<") && trimmed.length <= 240
            ? trimmed
            : `Gagal mengunduh ${fmt.label} dari platform sumber.`;
        throw new Error(message);
      }

      const bytes = await readResponseWithProgress(resp, (loaded, total) => {
        if (total > 0) {
          const pct = Math.min(100, Math.round((loaded / total) * 100));
          setDownloadNotice(`Mengunduh ${fmt.label}: ${pct}%`);
        } else if (loaded > 0) {
          setDownloadNotice(`Mengunduh ${fmt.label}: ${formatBytes(loaded)}`);
        }
      });

      if (bytes.byteLength === 0) {
        throw new Error(`File ${fmt.label} kosong dari server.`);
      }

      const fallbackName = sanitizeClientFilename(video.title, fmt.ext);
      const filename = extractFilenameFromDisposition(
        resp.headers.get("Content-Disposition"),
        fallbackName
      );
      const mime = resolveMimeType(fmt.ext, contentType);
      const copy = new Uint8Array(bytes);
      triggerBrowserDownload(new Blob([copy], { type: mime }), filename);
      recordDownload(video, fmt);
      setDownloadNotice(`Unduhan ${fmt.label} selesai.`);
    } catch (err) {
      if (err instanceof Error && err.name === "AbortError") {
        return;
      }
      setDownloadNotice("");
      setDownloadError(
        err instanceof Error && err.message
          ? err.message
          : `Gagal mengunduh ${fmt.label}. Coba pilihan format lain.`
      );
    } finally {
      if (dlAbortRef.current === controller) {
        dlAbortRef.current = null;
      }
      setClientDownloadId(null);
    }
  }

  function removeHistoryItem(id: string) {
    const next = history.filter((item) => item.id !== id);
    persistLocalHistory(next);

    if (isClerkClientEnabled && isSignedIn) {
      setRemoteHistory(next);
      fetch(`/api/history?id=${encodeURIComponent(id)}`, {
        method: "DELETE",
      }).catch(() => {});
    }
  }

  function clearHistory() {
    persistLocalHistory([]);
    if (isClerkClientEnabled && isSignedIn) {
      setRemoteHistory([]);
      fetch("/api/history", { method: "DELETE" }).catch(() => {});
    }
  }

  function getOrderedFormats(formats: VideoFormatOption[]) {
    if (preferredType === "audio") {
      return [...formats].sort((a, b) => {
        if (a.type === "audio" && b.type !== "audio") return -1;
        if (a.type !== "audio" && b.type === "audio") return 1;
        return 0;
      });
    }
    return formats;
  }

  const readyVideo =
    requestState.status === "ready" ? requestState.video : null;
  const primaryFormat = readyVideo
    ? resolvePrimaryFormat(readyVideo.formats, preferredType)
    : undefined;
  const has1080 = Boolean(
    readyVideo?.formats.some(
      (f) => f.type === "video" && f.resolution === 1080
    )
  );

  function renderDownloadAction(
    video: ExtractedVideo,
    fmt: VideoFormatOption,
    isPrimaryCta: boolean
  ) {
    const labelText = isPrimaryCta ? `Unduh ${fmt.label}` : "Unduh";
    const className = isPrimaryCta
      ? "inline-flex items-center justify-center gap-2 min-h-[44px] px-5 rounded-lg bg-[var(--accent)] text-[var(--accent-ink)] text-sm font-semibold hover:bg-[var(--accent-hover)] disabled:opacity-60 transition-colors shrink-0"
      : "inline-flex items-center justify-center gap-2 min-h-[44px] px-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-[var(--ink)] text-sm font-semibold hover:bg-[var(--surface-subtle)] disabled:opacity-60 transition-colors";

    const icon = (
      <svg
        width={isPrimaryCta ? 16 : 15}
        height={isPrimaryCta ? 16 : 15}
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
        <polyline points="7 10 12 15 17 10" />
        <line x1="12" x2="12" y1="15" y2="3" />
      </svg>
    );

    const isDownloadingThis = clientDownloadId === fmt.formatId;
    return (
      <button
        type="button"
        disabled={clientDownloadId !== null}
        onClick={() =>
          void (fmt.fallbackUrl
            ? handleClientFallbackDownload(video, fmt)
            : handleServerDownload(video, fmt))
        }
        className={className}
      >
        {icon}
        <span>{isDownloadingThis ? "Mengunduh..." : labelText}</span>
      </button>
    );
  }

  const hasUrlInput = urlInput.length > 0;

  return (
    <div className="space-y-10">
      {isClerkClientEnabled ? (
        <ClerkSyncBridge onAuthChange={setIsSignedIn} />
      ) : null}

      <section
        id="unduh"
        aria-label="Pengunduh video"
        className="border border-[var(--border)] bg-[var(--surface)] rounded-2xl p-5 sm:p-7 space-y-5 shadow-[0_1px_3px_rgba(22,22,21,0.04)]"
      >
        <form onSubmit={handleSubmit} noValidate className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <label
              htmlFor="video-url"
              className="text-sm font-semibold text-[var(--ink)]"
            >
              Tautan Video
            </label>
            <div
              role="group"
              aria-label="Prioritas format unduhan"
              className="inline-flex rounded-xl border border-[var(--border)] bg-[var(--surface-subtle)] p-1"
            >
              <button
                type="button"
                onClick={() => handlePreferredTypeChange("video")}
                aria-pressed={preferredType === "video"}
                className={`min-h-[36px] px-3 rounded-lg text-xs font-medium transition-colors ${
                  preferredType === "video"
                    ? "bg-[var(--surface)] text-[var(--ink)] shadow-xs"
                    : "text-[var(--muted)] hover:text-[var(--ink)]"
                }`}
              >
                Prioritas Video
              </button>
              <button
                type="button"
                onClick={() => handlePreferredTypeChange("audio")}
                aria-pressed={preferredType === "audio"}
                className={`min-h-[36px] px-3 rounded-lg text-xs font-medium transition-colors ${
                  preferredType === "audio"
                    ? "bg-[var(--surface)] text-[var(--ink)] shadow-xs"
                    : "text-[var(--muted)] hover:text-[var(--ink)]"
                }`}
              >
                Prioritas Audio
              </button>
            </div>
          </div>

          <div className="flex flex-col sm:flex-row gap-3">
            <div className="flex-1 flex items-center min-h-[48px] rounded-xl border border-[var(--border)] bg-[var(--bg)] focus-within:outline-2 focus-within:outline-[var(--accent)] focus-within:outline-offset-2">
              <input
                ref={inputRef}
                id="video-url"
                name="video-url"
                type="url"
                inputMode="url"
                autoComplete="off"
                spellCheck={false}
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                placeholder="Tempel tautan video..."
                className="flex-1 min-w-0 min-h-[46px] pl-4 pr-2 bg-transparent text-sm text-[var(--ink)] placeholder:text-[var(--muted)] font-mono focus:outline-none focus-visible:outline-none"
              />
              {hasUrlInput ? (
                <div className="flex items-center gap-1 pr-1.5 shrink-0">
                  {detectedPlatform ? (
                    <span className="px-2 py-0.5 rounded-md border border-[var(--border)] bg-[var(--surface)] text-xs font-medium text-[var(--ink)]">
                      {detectedPlatform}
                    </span>
                  ) : null}
                  <button
                    type="button"
                    onClick={() => {
                      setUrlInput("");
                      setClipboardNotice("");
                      inputRef.current?.focus();
                    }}
                    aria-label="Hapus isi tautan"
                    title="Hapus tautan"
                    className="h-9 w-9 rounded-lg text-[var(--muted)] hover:text-[var(--ink)] hover:bg-[var(--surface-subtle)] transition-colors inline-flex items-center justify-center"
                  >
                    <svg
                      width="15"
                      height="15"
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      aria-hidden="true"
                    >
                      <path d="M18 6 6 18M6 6l12 12" />
                    </svg>
                  </button>
                </div>
              ) : null}
            </div>

            <div className="flex gap-2">
              {!hasUrlInput ? (
                <button
                  type="button"
                  onClick={handlePasteClipboard}
                  className="min-h-[48px] px-4 rounded-xl border border-[var(--border)] bg-[var(--surface)] text-sm font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] active:scale-[0.99] transition-colors inline-flex items-center gap-2"
                >
                  <svg
                    width="16"
                    height="16"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <rect width="8" height="4" x="8" y="2" rx="1" ry="1" />
                    <path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2" />
                  </svg>
                  <span>Tempel</span>
                </button>
              ) : null}

              <button
                type="submit"
                disabled={requestState.status === "loading"}
                className="flex-1 sm:flex-initial min-h-[48px] px-6 rounded-xl bg-[var(--accent)] text-[var(--accent-ink)] text-sm font-semibold hover:bg-[var(--accent-hover)] disabled:opacity-60 active:scale-[0.99] transition-colors"
              >
                {requestState.status === "loading"
                  ? "Memproses..."
                  : "Ambil Video"}
              </button>
            </div>
          </div>

          {clipboardNotice ? (
            <p className="text-xs text-[var(--muted)]" role="status">
              {clipboardNotice}
            </p>
          ) : null}
        </form>

        <div aria-live="polite" className="pt-1">
          {requestState.status === "idle" ? (
            <div className="border-t border-[var(--border)] pt-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs text-[var(--muted)]">
              <p>Didukung: Instagram, YouTube, TikTok, X, dan Facebook</p>
              <p className="font-mono text-[11px]">
                Otomatis 1080p atau tertinggi
              </p>
            </div>
          ) : null}

          {requestState.status === "loading" ? (
            <div className="border border-[var(--border)] bg-[var(--bg)] rounded-xl p-4 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <svg
                  width="18"
                  height="18"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  className="animate-spin text-[var(--accent)] shrink-0"
                  aria-hidden="true"
                >
                  <path d="M21 12a9 9 0 1 1-6.219-8.56" />
                </svg>
                <p className="text-sm font-medium">
                  Mengambil informasi video dari {requestState.platform}...
                </p>
              </div>
              <button
                type="button"
                onClick={cancelFetch}
                className="min-h-[44px] px-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-sm font-medium hover:bg-[var(--surface-subtle)] transition-colors"
              >
                Batalkan
              </button>
            </div>
          ) : null}

          {requestState.status === "error" ? (
            <div
              role="alert"
              className="border border-[var(--error-border)] bg-[var(--error-bg)] text-[var(--error-ink)] rounded-xl p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4"
            >
              <div className="flex items-start gap-3">
                <svg
                  width="18"
                  height="18"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  className="mt-0.5 shrink-0"
                  aria-hidden="true"
                >
                  <circle cx="12" cy="12" r="10" />
                  <path d="M12 8v4M12 16h.01" />
                </svg>
                <div className="space-y-1">
                  <p className="text-sm font-semibold">
                    Video tidak dapat diproses
                  </p>
                  <p className="text-sm leading-relaxed">
                    {requestState.message}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => void extractVideo(urlInput)}
                className="min-h-[44px] px-4 rounded-lg border border-[var(--error-border)] bg-[var(--surface)] text-[var(--ink)] text-sm font-medium hover:bg-[var(--surface-subtle)] shrink-0 transition-colors"
              >
                Coba Lagi
              </button>
            </div>
          ) : null}

          {readyVideo ? (
            <div className="border-t border-[var(--border)] pt-5 grid grid-cols-1 md:grid-cols-[260px_1fr] gap-5 items-start">
              <div className="w-full overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--surface-subtle)] aspect-video flex items-center justify-center">
                {readyVideo.thumbnail && !thumbnailFailed ? (
                  <Image
                    src={readyVideo.thumbnail}
                    alt={`Thumbnail untuk ${readyVideo.title}`}
                    width={640}
                    height={360}
                    unoptimized
                    referrerPolicy="no-referrer"
                    onError={() => setThumbnailFailed(true)}
                    className="w-full h-full object-cover"
                  />
                ) : (
                  <span className="text-xs font-mono text-[var(--muted)] px-3 text-center">
                    Preview {readyVideo.platform}
                  </span>
                )}
              </div>

              <div className="space-y-4 min-w-0">
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2 text-xs font-mono text-[var(--muted)]">
                    <span className="px-2 py-0.5 rounded border border-[var(--border)] bg-[var(--bg)] text-[var(--ink)]">
                      {readyVideo.platform}
                    </span>
                    {readyVideo.duration ? (
                      <span>{readyVideo.duration}</span>
                    ) : null}
                    {readyVideo.author ? (
                      <span className="truncate max-w-[220px]">
                        {readyVideo.author}
                      </span>
                    ) : null}
                  </div>
                  <h3 className="text-base sm:text-lg font-bold leading-snug break-words">
                    {readyVideo.title}
                  </h3>
                </div>

                {primaryFormat ? (
                  <div className="border border-[var(--border)] bg-[var(--bg)] rounded-xl p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div className="space-y-0.5">
                      <p className="text-xs font-medium text-[var(--muted)]">
                        {preferredType === "audio"
                          ? "Audio Utama"
                          : has1080
                            ? "Pilihan Utama"
                            : "Resolusi Tertinggi"}
                      </p>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-bold">
                          {primaryFormat.label}
                        </span>
                        {formatBytes(primaryFormat.filesize) ? (
                          <span className="text-xs font-mono text-[var(--muted)]">
                            {formatBytes(primaryFormat.filesize)}
                          </span>
                        ) : null}
                      </div>
                    </div>

                    {renderDownloadAction(readyVideo, primaryFormat, true)}
                  </div>
                ) : null}

                {downloadNotice ? (
                  <div
                    role="status"
                    className="flex flex-wrap items-center justify-between gap-2 text-xs px-3 py-2 rounded-lg border border-[var(--success-border)] bg-[var(--success-bg)] text-[var(--success-ink)]"
                  >
                    <span>{downloadNotice}</span>
                    {clientDownloadId ? (
                      <button
                        type="button"
                        onClick={cancelClientDownload}
                        className="underline font-semibold"
                      >
                        Batal
                      </button>
                    ) : null}
                  </div>
                ) : null}

                {downloadError ? (
                  <p
                    role="alert"
                    className="text-xs px-3 py-2 rounded-lg border border-[var(--error-border)] bg-[var(--error-bg)] text-[var(--error-ink)]"
                  >
                    {downloadError}
                  </p>
                ) : null}

                <div className="space-y-2">
                  <p className="text-xs font-medium text-[var(--muted)]">
                    Semua format
                  </p>
                  <ul className="divide-y divide-[var(--border)] border border-[var(--border)] rounded-xl overflow-hidden bg-[var(--bg)]">
                    {getOrderedFormats(readyVideo.formats).map((fmt) => {
                      const sizeLabel = formatBytes(fmt.filesize);
                      const isSelectedPrimary = Boolean(
                        primaryFormat &&
                          primaryFormat.formatId === fmt.formatId &&
                          primaryFormat.ext === fmt.ext
                      );

                      return (
                        <li
                          key={`${fmt.formatId}-${fmt.ext}`}
                          className="flex flex-wrap items-center justify-between gap-3 px-4 py-3"
                        >
                          <div className="flex flex-wrap items-center gap-2.5 min-w-0">
                            <span className="text-sm font-semibold">
                              {fmt.label}
                            </span>
                            {isSelectedPrimary ? (
                              <span className="text-xs font-medium px-2 py-0.5 rounded border border-[var(--border)] bg-[var(--surface)] text-[var(--ink)]">
                                Utama
                              </span>
                            ) : null}
                            {sizeLabel ? (
                              <span className="text-xs font-mono text-[var(--muted)]">
                                {sizeLabel}
                              </span>
                            ) : null}
                          </div>

                          {renderDownloadAction(readyVideo, fmt, false)}
                        </li>
                      );
                    })}
                  </ul>
                </div>
              </div>
            </div>
          ) : null}
        </div>
      </section>

      <section
        id="riwayat"
        aria-labelledby="history-heading"
        className="space-y-4"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 id="history-heading" className="text-base font-semibold">
              Riwayat Unduhan
            </h2>
            <p className="text-xs text-[var(--muted)] mt-0.5">
              {isSignedIn
                ? "Tersinkronisasi ke akun Anda."
                : "Disimpan di browser ini. Masuk akun untuk sinkronisasi."}
            </p>
          </div>

          {history.length > 0 ? (
            <button
              type="button"
              onClick={clearHistory}
              className="min-h-[44px] px-3.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] transition-colors"
            >
              Bersihkan
            </button>
          ) : null}
        </div>

        {history.length === 0 ? (
          <div className="border border-dashed border-[var(--border)] rounded-xl p-4 text-sm text-[var(--muted)]">
            Belum ada riwayat unduhan.
          </div>
        ) : (
          <ul className="divide-y divide-[var(--border)] border border-[var(--border)] bg-[var(--surface)] rounded-xl overflow-hidden">
            {history.map((item) => (
              <li
                key={item.id}
                className="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
              >
                <div className="min-w-0 space-y-1">
                  <p className="text-sm font-medium truncate">{item.title}</p>
                  <div className="flex flex-wrap items-center gap-2 text-xs font-mono text-[var(--muted)]">
                    <span>{item.platform}</span>
                    <span>{item.formatLabel}</span>
                    {item.savedAt ? (
                      <span>{formatTimestamp(item.savedAt)}</span>
                    ) : null}
                  </div>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() => {
                      setUrlInput(item.sourceUrl);
                      void extractVideo(item.sourceUrl);
                    }}
                    className="min-h-[44px] px-3.5 rounded-lg border border-[var(--border)] bg-[var(--bg)] text-xs font-medium hover:bg-[var(--surface-subtle)] transition-colors"
                  >
                    Ambil Ulang
                  </button>
                  <button
                    type="button"
                    onClick={() => removeHistoryItem(item.id)}
                    aria-label={`Hapus riwayat ${item.title}`}
                    className="min-h-[44px] min-w-[44px] px-3 rounded-lg border border-[var(--border)] bg-[var(--bg)] text-xs font-medium text-[var(--muted)] hover:text-[var(--ink)] hover:bg-[var(--surface-subtle)] transition-colors"
                  >
                    Hapus
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
