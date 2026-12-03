"use client";

import { useSyncExternalStore } from "react";

const noSubscribe = () => () => {};

/** True for the view-only sign-in. The bot refuses every action for viewers anyway; this only hides the buttons. */
export function useViewer(): boolean {
  return useSyncExternalStore(
    noSubscribe,
    () => document.cookie.split("; ").includes("bfx_role=viewer"),
    () => false,
  );
}
