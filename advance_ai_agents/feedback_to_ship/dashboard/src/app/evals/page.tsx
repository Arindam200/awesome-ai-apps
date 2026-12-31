import type { Metadata } from "next";
import { Suspense } from "react";
import { EvalsView } from "@/components/EvalsView";
import { EvalsSkeleton } from "@/components/Skeleton";

export const metadata: Metadata = {
  title: "Evals",
  description:
    "How well the agents did their job: scores for the grouping, the quotes and the tickets of every checked run.",
};

export default function EvalsPage() {
  return (
    <Suspense fallback={<EvalsSkeleton />}>
      <EvalsView />
    </Suspense>
  );
}
