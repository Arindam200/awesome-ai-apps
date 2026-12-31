"use client";

import type { ReactNode } from "react";
import type { ApiError } from "@/api";
import { type Resource, useStore } from "./DataProvider";
import { Banner } from "./Panel";

/**
 * Shows a page once its data is there; until then, its skeleton or what went wrong. When a later refresh
 * fails, the page keeps what it showed and says so above it.
 */
export function Loaded<T>({
  resource,
  skeleton,
  children,
}: {
  resource: Resource<T>;
  skeleton: ReactNode;
  children: (data: T) => ReactNode;
}) {
  const { data, error } = resource;
  if (data !== null) {
    return (
      <>
        {error && <Problem error={error} stale />}
        {children(data)}
      </>
    );
  }
  return error ? <Problem error={error} /> : skeleton;
}

function Problem({ error, stale = false }: { error: ApiError; stale?: boolean }) {
  const { reload } = useStore();
  const title =
    error.code === "unreachable"
      ? "The API isn't answering"
      : stale
        ? "This couldn't be refreshed"
        : "This couldn't be loaded";
  return (
    <div role="alert" style={stale ? { marginBottom: "var(--gap)" } : undefined}>
      <Banner
        tone="hot"
        icon="alert"
        title={title}
        actions={
          <button type="button" className="button" onClick={() => void reload()}>
            Try again
          </button>
        }
      >
        {error.message}
      </Banner>
    </div>
  );
}
