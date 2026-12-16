"use client";

import Link from "next/link";
import { Show, UserButton } from "@clerk/nextjs";
import { isClerkClientEnabled } from "@/lib/auth-config";

function ClerkAuthControls() {
  return (
    <div className="flex items-center gap-2">
      <Show when="signed-out">
        <Link
          href="/sign-in"
          className="inline-flex items-center justify-center min-h-[44px] px-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-sm font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] transition-colors"
        >
          Masuk
        </Link>
      </Show>
      <Show when="signed-in">
        <div className="min-h-[44px] min-w-[44px] inline-flex items-center justify-center">
          <UserButton />
        </div>
      </Show>
    </div>
  );
}

function UnconfiguredAuthControls() {
  return (
    <Link
      href="/sign-in"
      className="inline-flex items-center justify-center min-h-[44px] px-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-sm font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] transition-colors"
    >
      Masuk
    </Link>
  );
}

export function AuthControls() {
  if (isClerkClientEnabled) {
    return <ClerkAuthControls />;
  }
  return <UnconfiguredAuthControls />;
}
