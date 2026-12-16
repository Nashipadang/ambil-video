export type PlatformName =
  | "YouTube"
  | "Instagram"
  | "TikTok"
  | "X"
  | "Facebook"
  | "Web";

export interface VideoFormatOption {
  formatId: string;
  label: string;
  ext: string;
  type: "video" | "audio";
  resolution?: number | null;
  filesize: number | null;
  needsMux?: boolean;
  isPrimary?: boolean;
  vUrl?: string;
  aUrl?: string;
  fallbackUrl?: string;
  aFallbackUrl?: string;
}

export interface ExtractedVideo {
  title: string;
  author: string;
  duration: string;
  thumbnail: string;
  platform: PlatformName;
  sourceUrl: string;
  formats: VideoFormatOption[];
}

export interface HistoryEntry {
  id: string;
  title: string;
  platform: PlatformName;
  sourceUrl: string;
  formatLabel: string;
  savedAt: string;
}

export type PreferredType = "video" | "audio";
