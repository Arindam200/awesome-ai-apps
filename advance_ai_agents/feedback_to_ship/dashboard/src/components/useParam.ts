"use client";

import { useSearchParams } from "next/navigation";
import { useCallback } from "react";

/** One value kept in the address bar, so what's open can be linked to and Back closes it. */
export function useParam(name: string): [string | null, (value: string | null) => void] {
  const params = useSearchParams();
  const value = params.get(name);
  const set = useCallback(
    (next: string | null) => {
      const query = new URLSearchParams(window.location.search);
      if (query.get(name) === next) {
        return;
      }
      if (next === null) {
        query.delete(name);
      } else {
        query.set(name, next);
      }
      window.history.pushState(null, "", query.size > 0 ? `?${query}` : window.location.pathname);
    },
    [name],
  );
  return [value, set];
}
