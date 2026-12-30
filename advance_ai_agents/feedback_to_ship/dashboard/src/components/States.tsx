"use client";

import type { ReactNode } from "react";
import type { ApiError } from "@/api";
import { type Resource, useStore } from "./DataProvider";
import { Banner } from "./Panel";

/** Shows a page once its data is there; until then, its skeleton or what went wrong. */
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
    return children(data);
  }
  return error ? <Problem error={error} /> : skeleton;
}

function Problem({ error }: { error: ApiError }) {
  const { reload } = useStore();
  return (
    <div role="alert">
      <Banner
        tone="hot"
        icon="alert"
        title={error.code === "unreachable" ? "The API isn't answering" : "This couldn't be loaded"}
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
