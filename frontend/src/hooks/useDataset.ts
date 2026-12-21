import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useParams } from "react-router-dom";

import { api, BASE } from "../api/client";
import type { DatasetDetail, DatasetStatus, SchemaTable } from "../types";

export const BUSY: DatasetStatus[] = ["UPLOADED", "QUEUED", "PARSING", "LOADING", "PROFILING"];

export const useDatasetId = () => Number(useParams().id);

/** The dataset, kept live over server-sent events while it is importing. */
export function useDataset(id: number) {
  const client = useQueryClient();
  const query = useQuery({ queryKey: ["dataset", id], queryFn: () => api.get<DatasetDetail>(`/datasets/${id}`) });
  const busy = query.data ? BUSY.includes(query.data.status) : false;
  useEffect(() => {
    if (!busy) return;
    const source = new EventSource(`${BASE}/datasets/${id}/events`);
    source.addEventListener("status", (event) => {
      const state = JSON.parse((event as MessageEvent<string>).data) as Partial<DatasetDetail>;
      client.setQueryData<DatasetDetail>(["dataset", id], (old) => old && { ...old, ...state });
      if (!BUSY.includes(state.status!)) {
        source.close();
        for (const key of [["dataset", id], ["preview", id], ["schema", id], ["rows", id], ["datasets"]])
          void client.invalidateQueries({ queryKey: key });
      }
    });
    source.addEventListener("deleted", () => source.close());
    return () => source.close();
  }, [busy, id, client]);
  return query;
}

export const useSchema = (id: number, enabled = true) =>
  useQuery({
    queryKey: ["schema", id],
    queryFn: () => api.get<{ tables: SchemaTable[] }>(`/datasets/${id}/schema`),
    enabled,
    staleTime: 60_000,
  });
