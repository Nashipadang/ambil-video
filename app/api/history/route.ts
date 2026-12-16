import { auth, clerkClient } from "@clerk/nextjs/server";
import { NextResponse } from "next/server";
import { isClerkServerEnabled } from "@/lib/auth-config";
import type { HistoryEntry, PreferredType } from "@/lib/types";

const MAX_HISTORY_ITEMS = 25;

interface UserMetadataShape {
  downloadHistory?: HistoryEntry[];
  preferredType?: PreferredType;
}

export async function GET() {
  if (!isClerkServerEnabled) {
    return NextResponse.json({
      enabled: false,
      authenticated: false,
      items: [] as HistoryEntry[],
      preferredType: "video" as PreferredType,
    });
  }

  try {
    const { userId } = await auth();
    if (!userId) {
      return NextResponse.json({
        enabled: true,
        authenticated: false,
        items: [] as HistoryEntry[],
        preferredType: "video" as PreferredType,
      });
    }

    const client = await clerkClient();
    const user = await client.users.getUser(userId);
    const meta = (user.privateMetadata || {}) as UserMetadataShape;

    return NextResponse.json({
      enabled: true,
      authenticated: true,
      items: Array.isArray(meta.downloadHistory) ? meta.downloadHistory : [],
      preferredType: meta.preferredType === "audio" ? "audio" : "video",
    });
  } catch (err) {
    console.error("Failed to fetch user history:", err);
    return NextResponse.json(
      { error: "Gagal memuat riwayat akun." },
      { status: 500 }
    );
  }
}

export async function POST(req: Request) {
  if (!isClerkServerEnabled) {
    return NextResponse.json(
      { error: "Autentikasi akun belum diaktifkan di server." },
      { status: 503 }
    );
  }

  try {
    const { userId } = await auth();
    if (!userId) {
      return NextResponse.json({ error: "Belum masuk akun." }, { status: 401 });
    }

    const body = (await req.json()) as {
      entry?: Omit<HistoryEntry, "id" | "savedAt">;
      preferredType?: PreferredType;
    };

    const client = await clerkClient();
    const user = await client.users.getUser(userId);
    const meta = (user.privateMetadata || {}) as UserMetadataShape;
    const existing = Array.isArray(meta.downloadHistory)
      ? meta.downloadHistory
      : [];

    let nextHistory = existing;
    if (body.entry && body.entry.sourceUrl && body.entry.title) {
      const newItem: HistoryEntry = {
        id: crypto.randomUUID(),
        title: String(body.entry.title).slice(0, 160),
        platform: body.entry.platform || "Web",
        sourceUrl: String(body.entry.sourceUrl).slice(0, 500),
        formatLabel: String(body.entry.formatLabel || "MP4").slice(0, 60),
        savedAt: new Date().toISOString(),
      };
      nextHistory = [
        newItem,
        ...existing.filter((item) => item.sourceUrl !== newItem.sourceUrl),
      ].slice(0, MAX_HISTORY_ITEMS);
    }

    const nextPreferred: PreferredType =
      body.preferredType === "audio" || body.preferredType === "video"
        ? body.preferredType
        : meta.preferredType === "audio"
          ? "audio"
          : "video";

    await client.users.updateUserMetadata(userId, {
      privateMetadata: {
        ...meta,
        downloadHistory: nextHistory,
        preferredType: nextPreferred,
      },
    });

    return NextResponse.json({
      items: nextHistory,
      preferredType: nextPreferred,
    });
  } catch (err) {
    console.error("Failed to save user history:", err);
    return NextResponse.json(
      { error: "Gagal menyimpan riwayat akun." },
      { status: 500 }
    );
  }
}

export async function DELETE(req: Request) {
  if (!isClerkServerEnabled) {
    return NextResponse.json(
      { error: "Autentikasi akun belum diaktifkan di server." },
      { status: 503 }
    );
  }

  try {
    const { userId } = await auth();
    if (!userId) {
      return NextResponse.json({ error: "Belum masuk akun." }, { status: 401 });
    }

    const { searchParams } = new URL(req.url);
    const id = searchParams.get("id");

    const client = await clerkClient();
    const user = await client.users.getUser(userId);
    const meta = (user.privateMetadata || {}) as UserMetadataShape;
    const existing = Array.isArray(meta.downloadHistory)
      ? meta.downloadHistory
      : [];

    const nextHistory = id ? existing.filter((item) => item.id !== id) : [];

    await client.users.updateUserMetadata(userId, {
      privateMetadata: {
        ...meta,
        downloadHistory: nextHistory,
      },
    });

    return NextResponse.json({ items: nextHistory });
  } catch (err) {
    console.error("Failed to delete user history:", err);
    return NextResponse.json(
      { error: "Gagal menghapus riwayat akun." },
      { status: 500 }
    );
  }
}
