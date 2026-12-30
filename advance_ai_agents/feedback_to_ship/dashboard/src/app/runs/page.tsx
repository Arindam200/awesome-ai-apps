import type { Metadata } from "next";
import { Suspense } from "react";
import { RunsView } from "@/components/RunsView";
import { RunsSkeleton } from "@/components/Skeleton";

export const metadata: Metadata = {
  title: "Runs",
  description:
    "Every weekly run of the feedback pipeline: where the reports came from, how far it got and what it cost.",
};

export default function RunsPage() {
  return (
    <Suspense fallback={<RunsSkeleton />}>
      <RunsView />
    </Suspense>
  );
}
