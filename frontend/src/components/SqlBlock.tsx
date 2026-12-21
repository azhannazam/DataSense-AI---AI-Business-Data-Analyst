import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronRight, Copy, Pencil } from "lucide-react";
import { useState } from "react";

import { api, ApiError } from "../api/client";
import { patchQuestion } from "../hooks/useSession";
import { plural } from "../lib/format";
import { tokens, type SqlToken } from "../lib/sql";
import type { Question, SqlAttempt } from "../types";
import { Button, cx, ErrorBanner, Modal, useToast } from "./ui";

const COLOURS: Record<SqlToken["kind"], string> = {
  plain: "",
  name: "",
  keyword: "font-medium text-brand-dark",
  string: "text-[#8a4b12]",
  number: "text-[#1f5f8b]",
  comment: "text-muted italic",
};

export function SqlText({ sql }: { sql: string }) {
  return (
    <pre
      tabIndex={0}
      aria-label="SQL"
      className="overflow-x-auto rounded-[0.45rem] bg-wash p-3 font-mono text-sm leading-relaxed whitespace-pre-wrap"
    >
      {tokens(sql).map((t, i) => (
        <span key={i} className={COLOURS[t.kind]}>
          {t.text}
        </span>
      ))}
    </pre>
  );
}

const ORIGIN = { LLM: "Model", LLM_REPAIR: "Model, corrected", USER_EDIT: "Your edit", PIN_REFRESH: "Dashboard" };

function outcome(a: SqlAttempt): string {
  if (a.guard_status === "REJECTED")
    return `Blocked before running. ${a.violations.map((v) => `${v.code}: ${v.detail}`).join("; ")}`;
  if (a.guard_status === "NOT_APPLICABLE") return a.exec_error ?? "No SQL was proposed.";
  if (a.exec_status === "SUCCEEDED") return "Ran successfully.";
  return a.exec_error ?? "Did not run.";
}

/** The SQL behind an answer, one click away, with every attempt that led to it. */
export function SqlBlock({ question }: { question: Question }) {
  const [editing, setEditing] = useState(false);
  const toast = useToast();
  const earlier = question.attempts.filter((a) => a.sql !== question.sql || a.exec_status !== "SUCCEEDED");
  if (!question.sql && earlier.every((a) => !a.sql)) return null;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(question.sql ?? "");
      toast("SQL copied");
    } catch {
      toast("Copying needs a secure connection. Select the text instead.", true); // plain http on a phone
    }
  };

  const edit = question.status !== "RUNNING" && (
    <Button size="sm" onClick={() => setEditing(true)}>
      <Pencil size={15} aria-hidden /> Edit and run
    </Button>
  );
  return (
    <details className="group/sql">
      <summary className="inline-flex min-h-10 cursor-pointer list-none items-center gap-1 rounded-[0.45rem] text-sm font-medium text-brand [&::-webkit-details-marker]:hidden">
        <ChevronRight size={16} aria-hidden className="transition-transform group-open/sql:rotate-90" />
        {question.sql_edited ? "SQL (edited by you)" : "SQL"}
        {question.attempts.length > 1 && (
          <span className="font-normal text-muted">, {plural(question.attempts.length, "attempt")}</span>
        )}
      </summary>
      <div className="mt-1 space-y-3">
        {question.sql && (
          <>
            <SqlText sql={question.sql} />
            <div className="flex flex-wrap gap-2">
              <Button size="sm" onClick={() => void copy()}>
                <Copy size={15} aria-hidden /> Copy
              </Button>
              {edit}
            </div>
          </>
        )}
        {earlier.length > 0 && question.status !== "RUNNING" && (
          <ol className="space-y-3 border-l-2 border-line pl-4 text-sm">
            {earlier.map((a) => (
              <li key={a.attempt_no}>
                <p className="mb-1">
                  <span className="font-medium">
                    Attempt {a.attempt_no} ({ORIGIN[a.origin]}).
                  </span>{" "}
                  <span className="break-words text-muted">{outcome(a)}</span>
                </p>
                {a.sql && <SqlText sql={a.sql} />}
              </li>
            ))}
          </ol>
        )}
        {!question.sql && edit}
      </div>
      {editing && <SqlEditor question={question} onClose={() => setEditing(false)} />}
    </details>
  );
}

function SqlEditor({ question, onClose }: { question: Question; onClose: () => void }) {
  const [sql, setSql] = useState(question.sql ?? question.attempts.filter((a) => a.sql).at(-1)?.sql ?? "");
  const client = useQueryClient();
  const run = useMutation({
    mutationFn: () => api.post<Question>(`/questions/${question.question_id}/sql`, { sql }),
    onSuccess: (answer) => {
      patchQuestion(client, question.session_id, question.question_id, answer);
      onClose();
    },
    onSettled: () => void client.invalidateQueries({ queryKey: ["session", question.session_id] }),
  });
  const details = run.error instanceof ApiError ? run.error.details : [];
  return (
    <Modal title="Edit and run SQL" onClose={onClose} wide>
      <p className="mb-3 text-muted">
        Only reading is possible: one SELECT over this dataset&rsquo;s tables. The result replaces this answer
        {question.pinned ? " and its pin on the dashboard" : ""}.
      </p>
      <label htmlFor="sql-editor" className="sr-only">
        SQL
      </label>
      <textarea
        id="sql-editor"
        autoFocus
        value={sql}
        onChange={(e) => setSql(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && sql.trim() && !run.isPending) run.mutate();
        }}
        spellCheck={false}
        rows={12}
        className="input resize-y font-mono text-sm"
      />
      <div className={cx("mt-3", !run.error && "hidden")}>
        <ErrorBanner error={run.error} />
        {details.length > 0 && (
          <ul className="mt-2 list-disc pl-6 text-sm text-bad">
            {details.map((d, i) => (
              <li key={i}>{d.detail}</li>
            ))}
          </ul>
        )}
      </div>
      <div className="mt-4 flex justify-end gap-2">
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="primary" busy={run.isPending} disabled={!sql.trim()} onClick={() => run.mutate()}>
          Run
        </Button>
      </div>
    </Modal>
  );
}
