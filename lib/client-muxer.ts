export interface ClientFFmpeg {
  load: (config: { coreURL: string; wasmURL: string }) => Promise<boolean>;
  writeFile: (path: string, data: Uint8Array) => Promise<boolean>;
  exec: (args: string[]) => Promise<number>;
  readFile: (path: string) => Promise<Uint8Array | string>;
  deleteFile: (path: string) => Promise<boolean>;
}

declare global {
  interface Window {
    FFmpegWASM?: {
      FFmpeg: new () => ClientFFmpeg;
    };
  }
}

const FFMPEG_UMD_CORE_BASE =
  "https://cdn.jsdelivr.net/npm/@ffmpeg/core@0.12.10/dist/umd";

let cachedInstance: ClientFFmpeg | null = null;
let loadingPromise: Promise<ClientFFmpeg> | null = null;

function loadScriptOnce(src: string): Promise<void> {
  return new Promise((resolve, reject) => {
    if (window.FFmpegWASM?.FFmpeg) {
      resolve();
      return;
    }
    const existing = document.querySelector<HTMLScriptElement>(
      `script[src="${src}"]`
    );
    if (existing) {
      existing.addEventListener("load", () => resolve(), { once: true });
      existing.addEventListener(
        "error",
        () => reject(new Error("Gagal memuat skrip FFmpeg.")),
        { once: true }
      );
      return;
    }
    const script = document.createElement("script");
    script.src = src;
    script.async = true;
    script.onload = () => resolve();
    script.onerror = () => reject(new Error("Gagal memuat skrip FFmpeg."));
    document.head.appendChild(script);
  });
}

async function fetchAsBlobUrl(url: string, mimeType: string): Promise<string> {
  const resp = await fetch(url);
  if (!resp.ok) {
    throw new Error(`HTTP ${resp.status}`);
  }
  const buf = await resp.arrayBuffer();
  return URL.createObjectURL(new Blob([buf], { type: mimeType }));
}

export async function getClientFFmpeg(): Promise<ClientFFmpeg> {
  if (cachedInstance) return cachedInstance;
  if (loadingPromise) return loadingPromise;

  loadingPromise = (async () => {
    await loadScriptOnce("/ffmpeg/ffmpeg.js");
    const Ctor = window.FFmpegWASM?.FFmpeg;
    if (!Ctor) {
      throw new Error("FFmpeg browser runtime tidak tersedia.");
    }
    const instance = new Ctor();
    const [coreURL, wasmURL] = await Promise.all([
      fetchAsBlobUrl(
        `${FFMPEG_UMD_CORE_BASE}/ffmpeg-core.js`,
        "text/javascript"
      ),
      fetchAsBlobUrl(
        `${FFMPEG_UMD_CORE_BASE}/ffmpeg-core.wasm`,
        "application/wasm"
      ),
    ]);
    await instance.load({ coreURL, wasmURL });
    cachedInstance = instance;
    return instance;
  })();

  try {
    return await loadingPromise;
  } catch (err) {
    loadingPromise = null;
    throw err;
  }
}
