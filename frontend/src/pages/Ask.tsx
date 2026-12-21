import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUp, Pencil, Plus, Trash2 } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { Navigate, useLocation, useNavigate, useOutletContext, useParams, useSearchParams } from "react-router-dom";

import { api } from "../api/client";
import { AnswerCard } from "../components/AnswerCard";
import { Button, Confirm, EmptyState, ErrorBanner, Field, IconButton, Modal, Spinner } from "../components/ui";
import { useSession, useSessions } from "../hooks/useSession";
import { useHealth } from "../hooks/useUser";
import { plural } from "../lib/format";
import type { DatasetDetail, Question, Session, SessionSummary } from "../types";

/** /datasets/:id/ask opens the latest analysis; /datasets/:id/ask/:sid one in particular; /ask/new starts one. */
export function AskPage() {
  const dataset = useOutletContext<DatasetDetail>();
  const { sid } = useParams();
  const [params] = useSearchParams();
  const sessions = useSessions(dataset.id);
  if (!sid) {
    if (sessions.isPending) return <Spinner />;
    if (sessions.error) return <ErrorBanner error={sessions.error} onRetry={() => void sessions.refetch()} />;
    const latest = sessions.data.items[0]?.id ?? "new";
    return <Navigate replace to={{ pathname: `/datasets/${dataset.id}/ask/${latest}`, search: params.toString() }} />;
  }
  return (
    <Analysis dataset={dataset} sessionId={sid === "new" ? null : Number(sid)} sessions={sessions.data?.items ?? []} />
  );
}

function Analysis({
  dataset,
  sessionId,
  sessions,
}: {
  dataset: DatasetDetail;
  sessionId: number | null;
  sessions: SessionSummary[];
}) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const location = useLocation();
  const { query, ask, busy } = useSession(dataset.id, sessionId);
  const session = sessionId === null ? null : query.data;
  const questions = session?.questions ?? [];
  const last = questions.at(-1);
  const end = useRef<HTMLDivElement>(null);

  const create = useMutation({
    mutationFn: () => api.post<SessionSummary>(`/datasets/${dataset.id}/sessions`, {}),
  });
  const submit = async (text: string, clarifies?: Question) => {
    if (sessionId !== null) return ask.mutateAsync({ text, clarifies, sid: sessionId });
    const created = await create.mutateAsync();
    client.setQueryData<Session>(["session", created.id], { ...created, questions: [] });
    // The new page asks the question itself, so the live connection belongs to the page that shows it.
    void navigate(`/datasets/${dataset.id}/ask/${created.id}`, { replace: true, state: { ask: text } });
  };

  const handed = (location.state as { ask?: string } | null)?.ask;
  const asked = useRef<string>(null);
  useEffect(() => {
    if (!handed || sessionId === null || asked.current === location.key) return;
    asked.current = location.key;
    void navigate({ pathname: location.pathname }, { replace: true, state: null });
    ask.mutate({ text: handed, sid: sessionId });
  }, [handed, sessionId, location.key, location.pathname, navigate, ask]);

  // Show the newest question, or the one linked to from the history.
  const count = questions.length;
  const loaded = query.isSuccess;
  useEffect(() => {
    if (!loaded || !count) return;
    const linked = location.hash && document.getElementById(location.hash.slice(1));
    if (linked) linked.scrollIntoView({ block: "start" });
    else end.current?.scrollIntoView({ block: "end" });
  }, [loaded, count, location.hash]);
  // An answer is taller than the line that announced it: bring its beginning into view when it arrives.
  const running = last?.status === "RUNNING" ? last.question_id : null;
  const waited = useRef<number>(null);
  useEffect(() => {
    if (running === null && waited.current !== null && waited.current === last?.question_id)
      document.getElementById(`q-${waited.current}`)?.scrollIntoView({ block: "start" });
    waited.current = running;
  }, [running, last?.question_id]);

  if (sessionId !== null && query.isPending) return <Spinner />;
  if (sessionId !== null && query.error)
    return (
      <EmptyState
        title="Analysis not found"
        action={<Button onClick={() => void navigate(`/datasets/${dataset.id}/ask/new`)}>Start a new one</Button>}
      >
        It may have been deleted.
      </EmptyState>
    );
  const open = last?.status === "NEEDS_CLARIFICATION" ? last : undefined;
  return (
    <div className="mx-auto flex min-h-[calc(100dvh-9rem)] max-w-5xl flex-col lg:min-h-[calc(100dvh-3rem)]">
      <AnalysisHeader dataset={dataset} session={session ?? null} sessions={sessions} />
      {session && session.question_count > questions.length && (
        <p className="mb-4 text-sm text-muted">
          Showing the latest {plural(questions.length, "question")}. Older ones are in the history.
        </p>
      )}
      <div className="flex-1 space-y-5">
        {questions.map((q) => (
          <AnswerCard
            key={q.question_id}
            question={q}
            busy={busy || q !== last}
            onAnswer={(option) => void submit(option, q).catch(() => undefined)}
          />
        ))}
        {questions.length === 0 && !busy && (
          <Starters dataset={dataset} onPick={(text) => void submit(text).catch(() => undefined)} />
        )}
        {busy && (last === undefined || last.status !== "RUNNING") && <Spinner label="Sending your question…" />}
      </div>
      <Composer
        key={sessionId}
        busy={busy || create.isPending}
        error={ask.error ?? create.error}
        open={open}
        onSubmit={(text, isNew) => submit(text, isNew ? undefined : open)}
      />
      <div ref={end} />
    </div>
  );
}

function AnalysisHeader({
  dataset,
  session,
  sessions,
}: {
  dataset: DatasetDetail;
  session: Session | null;
  sessions: SessionSummary[];
}) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const [dialog, setDialog] = useState<"rename" | "delete" | null>(null);
  const go = (id: string | number) => void navigate(`/datasets/${dataset.id}/ask/${id}`);
  const remove = useMutation({
    mutationFn: () => api.delete(`/sessions/${session!.id}`),
    onSuccess: async () => {
      setDialog(null);
      await client.invalidateQueries({ queryKey: ["sessions", dataset.id] });
      void client.invalidateQueries({ queryKey: ["history", dataset.id] });
      void navigate(`/datasets/${dataset.id}/ask`, { replace: true });
    },
  });
  return (
    <header className="mb-5 flex flex-wrap items-end gap-2">
      <h1 className="sr-only">Ask about {dataset.name}</h1>
      <div className="min-w-0 flex-1 basis-60">
        <label htmlFor="analysis" className="mb-1 block text-sm font-medium">
          Analysis
        </label>
        <select
          id="analysis"
          className="input truncate"
          value={session?.id ?? "new"}
          onChange={(e) => go(e.target.value)}
        >
          {!session && <option value="new">New analysis</option>}
          {session && !sessions.some((s) => s.id === session.id) && <option value={session.id}>{session.title}</option>}
          {sessions.map((s) => (
            <option key={s.id} value={s.id}>
              {s.title}
            </option>
          ))}
        </select>
      </div>
      {session && (
        <>
          <IconButton label="Rename analysis" onClick={() => setDialog("rename")}>
            <Pencil size={18} />
          </IconButton>
          <IconButton label="Delete analysis" onClick={() => setDialog("delete")}>
            <Trash2 size={18} />
          </IconButton>
          <Button onClick={() => go("new")}>
            <Plus size={16} aria-hidden /> New
          </Button>
        </>
      )}
      {session && dialog === "rename" && <Rename session={session} onClose={() => setDialog(null)} />}
      {session && dialog === "delete" && (
        <Confirm
          title="Delete this analysis?"
          body={`Its ${plural(session.question_count, "question")} and their results will be deleted. Your data stays.`}
          action="Delete"
          busy={remove.isPending}
          error={remove.error}
          onConfirm={() => remove.mutate()}
          onClose={() => setDialog(null)}
        />
      )}
    </header>
  );
}

function Rename({ session, onClose }: { session: Session; onClose: () => void }) {
  const client = useQueryClient();
  const [title, setTitle] = useState(session.title);
  const save = useMutation({
    mutationFn: () => api.patch(`/sessions/${session.id}`, { title }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["sessions", session.dataset_id] });
      void client.invalidateQueries({ queryKey: ["session", session.id] });
      onClose();
    },
  });
  return (
    <Modal title="Rename analysis" onClose={onClose}>
      <form
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <Field label="Name">
          {(id) => (
            <input
              id={id}
              autoFocus
              className="input"
              required
              maxLength={120}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
          )}
        </Field>
        <div className="mt-3">
          <ErrorBanner error={save.error} />
        </div>
        <div className="mt-4 flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" busy={save.isPending} disabled={!title.trim()}>
            Save
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function Starters({ dataset, onPick }: { dataset: DatasetDetail; onPick: (text: string) => void }) {
  const query = useQuery({
    queryKey: ["suggestions", dataset.id],
    queryFn: () => api.get<{ items: string[] }>(`/datasets/${dataset.id}/suggested-questions`),
    staleTime: 300_000,
  });
  return (
    <section className="py-6 md:py-12">
      <h2 className="text-2xl font-semibold tracking-tight">Ask about {dataset.name}</h2>
      <p className="mt-1 max-w-prose text-muted">
        Write a question in plain English. You get the result, a short summary and the SQL that produced it.
      </p>
      {query.data && query.data.items.length > 0 && (
        <ul className="mt-5 grid grid-cols-1 gap-2 md:grid-cols-2">
          {query.data.items.map((text) => (
            <li key={text}>
              <button
                type="button"
                onClick={() => onPick(text)}
                className="panel h-full min-h-12 w-full px-4 py-3 text-left transition-colors hover:border-brand hover:bg-brand-soft/40"
              >
                {text}
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Composer({
  busy,
  error,
  open,
  onSubmit,
}: {
  busy: boolean;
  error: unknown;
  open: Question | undefined; // a clarifying question waiting for an answer
  onSubmit: (text: string, isNew: boolean) => Promise<void>;
}) {
  const [params, setParams] = useSearchParams();
  const [text, setText] = useState(params.get("q") ?? "");
  const [passed, setPassed] = useState<number | null>(null); // the clarifying question the user does not want to answer
  const answering = open !== undefined && passed !== open.question_id;
  const input = useRef<HTMLTextAreaElement>(null);
  const health = useHealth();
  const offline = health.data && (health.data.ollama !== "ok" || !health.data.model.present);

  useEffect(() => {
    const field = input.current;
    if (!field) return;
    field.style.height = "auto";
    field.style.height = `${Math.min(field.scrollHeight, 160)}px`;
  }, [text]);

  const send = () => {
    const question = text.trim();
    if (!question || busy) return;
    setText("");
    if (params.has("q")) setParams({}, { replace: true });
    onSubmit(question, !answering).catch(() => setText((now) => now || question)); // keep the words if sending failed
  };
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        send();
      }}
      className="sticky bottom-[calc(3.75rem+env(safe-area-inset-bottom))] z-10 -mx-4 mt-5 space-y-2 bg-paper/95 px-4 pt-2 pb-3 lg:bottom-0 lg:pb-5"
    >
      <ErrorBanner error={error} />
      {offline && (
        <p className="rounded-[0.45rem] bg-warn-soft px-3 py-2 text-sm text-warn">
          {health.data?.ollama !== "ok"
            ? "The AI model is offline. Start Ollama to ask new questions. Earlier answers still work."
            : `The model is not installed. Run: ${health.data?.model.fix}`}
        </p>
      )}
      {answering && (
        <p className="flex flex-wrap items-center gap-x-3 text-sm text-muted">
          What you type answers the question above.
          <button
            type="button"
            className="min-h-10 font-medium text-brand hover:underline"
            onClick={() => {
              setPassed(open.question_id);
              input.current?.focus();
            }}
          >
            Ask something new instead
          </button>
        </p>
      )}
      <div className="flex items-end gap-2 rounded-[0.625rem] border border-[#b4c0ba] bg-white p-2 focus-within:border-brand focus-within:ring-2 focus-within:ring-brand/25">
        <label htmlFor="question" className="sr-only">
          {answering ? open.clarification_question : "Your question"}
        </label>
        <textarea
          id="question"
          ref={input}
          rows={1}
          maxLength={1000}
          value={text}
          placeholder={answering ? "Type your answer" : "Ask a question about this data"}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              send();
            }
          }}
          className="min-h-10 flex-1 resize-none bg-transparent px-2 py-2 text-base outline-none placeholder:text-muted"
        />
        <button
          type="submit"
          aria-label="Ask"
          title={busy ? "Wait for the current answer" : "Ask"}
          disabled={busy || !text.trim()}
          className="grid size-10 shrink-0 place-items-center rounded-[0.45rem] bg-brand text-white transition-colors hover:bg-brand-dark disabled:bg-[#8fb3a9]"
        >
          <ArrowUp size={20} />
        </button>
      </div>
    </form>
  );
}
