import { QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import { ApiError } from "./api/client";
import { AppShell } from "./components/AppShell";
import { DatasetLayout } from "./components/DatasetLayout";
import { EmptyState, ToastProvider } from "./components/ui";
import { AnomaliesPage, AnomalyRedirect } from "./pages/Anomalies";
import { AnomalyPage } from "./pages/Anomaly";
import { AskPage } from "./pages/Ask";
import { AuthPage } from "./pages/Auth";
import { DashboardPage } from "./pages/Dashboard";
import { DatasetsPage } from "./pages/Datasets";
import { EvaluationPage } from "./pages/Evaluation";
import { HistoryPage, SessionRedirect } from "./pages/History";
import { ImportReviewPage } from "./pages/ImportReview";
import { OverviewPage } from "./pages/Overview";
import { SettingsPage } from "./pages/Settings";

const client: QueryClient = new QueryClient({
  queryCache: new QueryCache({
    onError: (error, query) => {
      // An expired session on any screen returns to the login page.
      if (error instanceof ApiError && error.status === 401 && query.queryKey[0] !== "me")
        client.setQueryData(["me"], null);
    },
  }),
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      retry: (count, error) => !(error instanceof ApiError && error.status > 0) && count < 2,
    },
  },
});

export function App() {
  return (
    <QueryClientProvider client={client}>
      <ToastProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<AuthPage />} />
            <Route path="/setup" element={<AuthPage />} />
            <Route element={<AppShell />}>
              <Route path="/datasets" element={<DatasetsPage />} />
              <Route path="/datasets/:id/import" element={<ImportReviewPage />} />
              <Route path="/datasets/:id" element={<DatasetLayout />}>
                <Route index element={<OverviewPage />} />
                <Route path="ask" element={<AskPage />} />
                <Route path="ask/:sid" element={<AskPage />} />
                <Route path="anomalies" element={<AnomaliesPage />} />
                <Route path="anomalies/:aid" element={<AnomalyPage />} />
                <Route path="dashboard" element={<DashboardPage />} />
                <Route path="history" element={<HistoryPage />} />
              </Route>
              <Route path="/anomalies/:aid" element={<AnomalyRedirect />} />
              <Route path="/sessions/:sid" element={<SessionRedirect />} />
              <Route path="/evaluation" element={<EvaluationPage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="/" element={<Navigate to="/datasets" replace />} />
              <Route path="*" element={<EmptyState title="Page not found">Choose Datasets to continue.</EmptyState>} />
            </Route>
          </Routes>
        </BrowserRouter>
      </ToastProvider>
    </QueryClientProvider>
  );
}
