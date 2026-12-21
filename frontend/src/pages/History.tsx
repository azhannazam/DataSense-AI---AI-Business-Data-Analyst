import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { RotateCcw, Search, ThumbsDown, ThumbsUp } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, Navigate, useOutletContext, useParams } from "react-router-dom";

import { api } from "../api/client";
import { Pager } from "../components/DataGrid";
import { Badge, EmptyState, ErrorBanner, linkButton, PageHeader, Spinner, type Tone } from "../components/ui";
import { formatWhen, plural } from "../lib/format";
import type { DatasetDetail, HistoryItem, QuestionStatus, Session } from "../types";

const STATUS: Record<QuestionStatus, { label: string; tone: Tone }> = {
  RUNNING: { label: "Running", tone: "brand" },
  ANSWERED: { label: "Answered", tone: "neutral" },
  NEEDS_CLARIFICATION: { label: "Needs your answer", tone: "brand" },
  REFUSED: { label: "Declined", tone: "neutral" },
  FAILED: { label: "Failed", tone: "bad" },
  CANCELLED: { label: "Cancelled", tone: "neutral" },
};
const PAGE = 30;

export function HistoryPage() {
  const dataset = useOutletContext<DatasetDetail>();
  const [search, setSearch] = useState("");
  const [text, setText] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  useEffect(() => {
    const timer = setTimeout(() => {
      setText(search);
      setPage(1);
    }, 250);
    return () => clearTimeout(timer);
  }, [search]);
  const query = useQuery({
    queryKey: ["history", dataset.id, text, status, page],
    queryFn: () =>
      api.get<{ items: HistoryItem[]; total: number }>(
        `/datasets/${dataset.id}/history?` +
          new URLSearchParams({
            q: text,
            page: String(page),
            page_size: String(PAGE),
            ...(status && { status }),
          }).toString(),
      ),
    placeholderData: keepPreviousData,
  });
  const base = `/datasets/${dataset.id}/ask`;
  const filtered = text !== "" || status !== "";
  return (
    <>
      <PageHeader title="History" sub={query.data && plural(query.data.total, "question")} />
      <div className="mb-4 flex flex-wrap gap-2">
        <div className="relative min-w-0 flex-1 basis-60">
          <Search size={17} className="absolute top-1/2 left-3 -translate-y-1/2 text-muted" aria-hidden />
          <input
            type="search"
            aria-label="Search questions"
            placeholder="Search questions"
            className="input !pl-9"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <select
          aria-label="Status"
          className="input !w-auto"
          value={status}
          onChange={(e) => {
            setStatus(e.target.value);
            setPage(1);
          }}
        >
          <option value="">Any status</option>
          {Object.entries(STATUS).map(([key, { label }]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </div>
      <ErrorBanner error={query.error} onRetry={() => void query.refetch()} />
      {query.isPending && <Spinner />}
      {query.data?.items.length === 0 &&
        (filtered ? (
          <EmptyState title="No matching questions">Try other words or another status.</EmptyState>
        ) : (
          <EmptyState
            title="No questions yet"
            action={
              <Link className={linkButton("primary")} to={base}>
                Ask the first question
              </Link>
            }
          />
        ))}
      {query.data && query.data.items.length > 0 && (
        <ul className="panel divide-y divide-line">
          {query.data.items.map((item) => (
            <li key={item.question_id} className="flex items-start gap-3 p-4">
              <div className="min-w-0 flex-1">
                <Link
                  to={`${base}/${item.session_id}#q-${item.question_id}`}
                  className="font-medium break-words hover:text-brand hover:underline"
                >
                  {item.text}
                </Link>
                {(item.answer_text ?? item.error_message) && (
                  <p className="mt-0.5 line-clamp-2 text-sm text-muted">{item.answer_text ?? item.error_message}</p>
                )}
                <p className="mt-1.5 flex flex-wrap items-center gap-2 text-sm text-muted">
                  {item.status !== "ANSWERED" && (
                    <Badge tone={STATUS[item.status].tone}>{STATUS[item.status].label}</Badge>
                  )}
                  {formatWhen(item.created_at)}
                  {item.row_count !== null && `, ${plural(item.row_count, "row")}`}
                  {item.rating === 1 && <ThumbsUp size={15} role="img" aria-label="Rated correct" />}
                  {item.rating === -1 && <ThumbsDown size={15} role="img" aria-label="Rated wrong" />}
                </p>
              </div>
              <Link
                to={{ pathname: `${base}/new`, search: new URLSearchParams({ q: item.text }).toString() }}
                title="Ask again"
                aria-label={`Ask again: ${item.text}`}
                className="grid size-10 shrink-0 place-items-center rounded-[0.45rem] text-muted hover:bg-wash hover:text-ink"
              >
                <RotateCcw size={17} />
              </Link>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-4">
        <Pager page={page} pages={Math.ceil((query.data?.total ?? 0) / PAGE)} onPage={setPage} />
      </div>
    </>
  );
}

/** Short links: /sessions/:sid opens the analysis inside its dataset. */
export function SessionRedirect() {
  const { sid } = useParams();
  const query = useQuery({ queryKey: ["session", Number(sid)], queryFn: () => api.get<Session>(`/sessions/${sid}`) });
  if (query.isPending) return <Spinner />;
  if (!query.data) return <ErrorBanner error={query.error} />;
  return <Navigate replace to={`/datasets/${query.data.dataset_id}/ask/${sid}`} />;
}
