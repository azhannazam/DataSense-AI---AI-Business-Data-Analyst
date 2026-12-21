import { Navigate, Outlet } from "react-router-dom";

import { BUSY, useDataset, useDatasetId } from "../hooks/useDataset";
import { ImportFailed, Importing } from "../pages/ImportReview";
import { EmptyState, ErrorBanner, Spinner } from "./ui";

/** Loads the dataset once for all its pages and handles every state other than READY. */
export function DatasetLayout() {
  const id = useDatasetId();
  const query = useDataset(id);
  if (query.isPending) return <Spinner />;
  const dataset = query.data;
  if (!dataset) return <ErrorBanner error={query.error} onRetry={() => void query.refetch()} />;
  if (BUSY.includes(dataset.status)) return <Importing dataset={dataset} />;
  if (dataset.status === "NEEDS_REVIEW")
    return dataset.is_owner ? (
      <Navigate to={`/datasets/${id}/import`} replace />
    ) : (
      <EmptyState title="Not ready yet">Its owner has not finished importing it.</EmptyState>
    );
  if (dataset.status === "FAILED") return <ImportFailed dataset={dataset} />;
  return <Outlet key={id} context={dataset} />;
}
