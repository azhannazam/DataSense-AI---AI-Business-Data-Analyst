import { type QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";

import { api } from "../api/client";
import { stream, type StreamEvent } from "../api/stream";
import type { Question, Session, SessionSummary } from "../types";

export const useSessions = (datasetId: number) =>
  useQuery({
    queryKey: ["sessions", datasetId],
    queryFn: () => api.get<{ items: SessionSummary[] }>(`/datasets/${datasetId}/sessions`),
  });

const BLANK: Omit<Question, "question_id" | "session_id" | "dataset_id" | "text" | "created_at"> = {
  intent: null,
  status: "RUNNING",
  answer_text: null,
  answer_source: null,
  assumptions: [],
  clarification_question: null,
  options: [],
  refusal_reason: null,
  columns: [],
  rows: [],
  rows_missing: false,
  row_count: null,
  truncated: false,
  chart: null,
  chart_source: null,
  sql: null,
  sql_edited: false,
  attempts: [],
  timings: {},
  model_name: null,
  anomaly_run_id: null,
  error: null,
  rating: 0,
  rating_comment: null,
  pinned: false,
};

export function patchQuestion(client: QueryClient, sessionId: number, id: number, changes: Partial<Question>) {
  client.setQueryData<Session>(
    ["session", sessionId],
    (old) => old && { ...old, questions: old.questions.map((q) => (q.question_id === id ? { ...q, ...changes } : q)) },
  );
}

/** What an event changes on the question it belongs to. */
export function changesFor({ event, data }: StreamEvent): Partial<Question> {
  if (event === "stage") return { stage: String(data.stage) };
  if (event === "sql.proposed") return { sql: String(data.sql) };
  if (event === "result.ready") return { ...(data as Partial<Question>), stage: "SUMMARISING" };
  if (event === "answer.completed") return { ...(data as Partial<Question>), stage: undefined };
  if (event === "error")
    return { status: "FAILED", error: { code: String(data.code), message: String(data.message) }, stage: undefined };
  return {};
}

/**
 * A session with live answers. Events are written into the query cache, so the cached session is the only
 * copy of the thread. If the connection drops, the server keeps answering and this falls back to polling.
 */
export function useSession(datasetId: number, sessionId: number | null) {
  const client = useQueryClient();
  const [streaming, setStreaming] = useState<number | "new" | null>(null);
  const abort = useRef<AbortController>(null);
  const query = useQuery({
    queryKey: ["session", sessionId],
    queryFn: () => api.get<Session>(`/sessions/${sessionId}`),
    enabled: sessionId !== null,
    refetchInterval: (q) =>
      streaming === null && q.state.data?.questions.some((x) => x.status === "RUNNING") ? 3000 : false,
  });

  const follow = useCallback(
    async (sid: number, path: string, body?: { text: string; clarification_of?: number }, shown?: string) => {
      abort.current?.abort();
      const controller = new AbortController();
      abort.current = controller;
      setStreaming("new");
      let id: number | null = null;
      try {
        await stream(
          path,
          body,
          (e) => {
            if (e.event === "question.created") {
              id = Number(e.data.question_id);
              setStreaming(id);
              const question = {
                ...BLANK,
                question_id: id,
                session_id: sid,
                dataset_id: datasetId,
                text: shown ?? "",
                created_at: new Date().toISOString(),
              };
              client.setQueryData<Session>(
                ["session", sid],
                (old) =>
                  old &&
                  (old.questions.some((q) => q.question_id === id)
                    ? old
                    : { ...old, questions: [...old.questions, question] }),
              );
            } else {
              const target = id ?? Number(e.data.question_id);
              patchQuestion(client, sid, target, changesFor(e));
            }
          },
          controller.signal,
        );
      } finally {
        if (abort.current === controller) {
          abort.current = null;
          setStreaming(null);
          void client.invalidateQueries({ queryKey: ["session", sid] });
          void client.invalidateQueries({ queryKey: ["sessions", datasetId] });
          void client.invalidateQueries({ queryKey: ["history", datasetId] });
          void client.invalidateQueries({ queryKey: ["datasets"] });
        }
      }
    },
    [client, datasetId],
  );

  useEffect(() => () => abort.current?.abort(), [sessionId]);

  // Reload or return to the page while an answer is being worked on: pick up its events again.
  const pending = query.data?.questions.find((q) => q.status === "RUNNING")?.question_id;
  useEffect(() => {
    if (sessionId === null || !pending || abort.current) return;
    follow(sessionId, `/questions/${pending}/events`).catch(() => undefined); // polling takes over
  }, [pending, sessionId, follow]);

  const ask = useMutation({
    mutationFn: async ({ text, clarifies, sid }: { text: string; clarifies?: Question; sid: number }) => {
      const shown = clarifies ? `${clarifies.text} (I mean: ${text})` : text;
      const body = clarifies ? { text, clarification_of: clarifies.question_id } : { text };
      await follow(sid, `/sessions/${sid}/questions`, body, shown);
    },
  });
  return { query, ask, busy: streaming !== null || pending !== undefined };
}
