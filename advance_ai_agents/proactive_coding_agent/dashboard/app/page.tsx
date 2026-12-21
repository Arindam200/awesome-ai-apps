import { connection } from "next/server";
import { DataSource } from "@/components/DataSource";
import { loadDashboardData } from "@/lib/data";

export default async function Page() {
  // Read the run files on every request, so a new run shows up on refresh.
  await connection();

  try {
    // Shows the local/demo data first; "Connect your repo" switches to a repo's live records.
    return <DataSource demo={await loadDashboardData()} />;
  } catch (error) {
    return (
      <div className="page">
        <section className="banner lvl-red">
          <div className="banner-head"><h1>Could not load the run records</h1></div>
          <p className="banner-sub">
            The dashboard reads <span className="mono">routines.json</span> and one JSON file per run from{" "}
            <span className="mono">sample-runs/</span> (or the folder set in <span className="mono">RUNS_DIR</span>).{" "}
            {error instanceof Error ? error.message : String(error)}
          </p>
        </section>
      </div>
    );
  }
}
