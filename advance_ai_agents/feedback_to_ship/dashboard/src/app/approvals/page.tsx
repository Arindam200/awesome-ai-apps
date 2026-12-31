import type { Metadata } from "next";
import { Suspense } from "react";
import { ApprovalsView } from "@/components/ApprovalsView";
import { ApprovalsSkeleton } from "@/components/Skeleton";

export const metadata: Metadata = {
  title: "Approvals",
  description:
    "Review the GitHub tickets drafted from user feedback, with the real quotes behind each one. Nothing is posted until you approve it.",
};

export default function ApprovalsPage() {
  return (
    <Suspense fallback={<ApprovalsSkeleton />}>
      <ApprovalsView />
    </Suspense>
  );
}
