import type { Metadata } from "next";
import { Suspense } from "react";
import { RadarView } from "@/components/RadarView";
import { OverviewSkeleton } from "@/components/Skeleton";

export const metadata: Metadata = {
  title: { absolute: "Feedback-to-Ship: turn user feedback into GitHub tickets" },
};

export default function OverviewPage() {
  return (
    <Suspense fallback={<OverviewSkeleton />}>
      <RadarView />
    </Suspense>
  );
}
