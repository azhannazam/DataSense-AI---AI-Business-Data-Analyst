import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Pin, ThumbsDown, ThumbsUp } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link } from "react-router-dom";

import { api } from "../api/client";
import { patchQuestion } from "../hooks/useSession";
import type { Question, Rating } from "../types";
import { Button, cx, ErrorBanner, Field, IconButton, linkButton, messageOf, Modal, useToast } from "./ui";

/** Rate an answer and keep it on the dashboard. */
export function AnswerActions({ question: q }: { question: Question }) {
  const client = useQueryClient();
  const toast = useToast();
  const [explaining, setExplaining] = useState(false);
  const rate = useMutation({
    mutationFn: (body: { rating: Rating; comment: string | null }) =>
      api.put<{ rating: Rating; comment: string | null }>(`/questions/${q.question_id}/feedback`, body),
    onSuccess: (saved) => {
      patchQuestion(client, q.session_id, q.question_id, { rating: saved.rating, rating_comment: saved.comment });
      void client.invalidateQueries({ queryKey: ["history"] });
      setExplaining(false);
    },
  });
  const pin = useMutation({
    mutationFn: () => api.post(`/datasets/${q.dataset_id}/pins`, { question_id: q.question_id }),
    onSuccess: () => {
      patchQuestion(client, q.session_id, q.question_id, { pinned: true });
      void client.invalidateQueries({ queryKey: ["pins", q.dataset_id] });
      toast("Pinned to the dashboard");
    },
    onError: (error) => toast(messageOf(error), true),
  });
  const thumb = (active: boolean) => cx(active && "!bg-brand-soft !text-brand-dark");
  return (
    <>
      <div role="group" aria-label="Rate this answer" className="flex">
        <IconButton
          label="Correct"
          aria-pressed={q.rating === 1}
          disabled={rate.isPending}
          className={thumb(q.rating === 1)}
          onClick={() =>
            rate.mutate(
              { rating: q.rating === 1 ? 0 : 1, comment: null },
              { onError: (error) => toast(messageOf(error), true) },
            )
          }
        >
          <ThumbsUp size={17} />
        </IconButton>
        <IconButton
          label="Wrong"
          aria-pressed={q.rating === -1}
          className={thumb(q.rating === -1)}
          onClick={() => {
            rate.reset();
            setExplaining(true);
          }}
        >
          <ThumbsDown size={17} />
        </IconButton>
      </div>
      {q.sql &&
        q.anomaly_run_id === null &&
        (q.pinned ? (
          <Link className={linkButton()} to={`/datasets/${q.dataset_id}/dashboard`}>
            <Pin size={16} fill="currentColor" aria-hidden /> On dashboard
          </Link>
        ) : (
          <Button busy={pin.isPending} onClick={() => pin.mutate()}>
            {!pin.isPending && <Pin size={16} aria-hidden />} Pin
          </Button>
        ))}
      {explaining && (
        <Modal title="What is wrong?" onClose={() => setExplaining(false)}>
          <form
            className="space-y-4"
            onSubmit={(e: FormEvent<HTMLFormElement>) => {
              e.preventDefault();
              const comment = String(new FormData(e.currentTarget).get("comment")).trim();
              rate.mutate({ rating: -1, comment: comment || null });
            }}
          >
            <Field label="Comment (optional)" hint="Kept with the question on this server.">
              {(id) => (
                <textarea
                  id={id}
                  name="comment"
                  rows={3}
                  maxLength={500}
                  className="input"
                  defaultValue={q.rating_comment ?? ""}
                />
              )}
            </Field>
            <ErrorBanner error={rate.error} />
            <div className="flex flex-wrap gap-2">
              <Button type="submit" variant="primary" busy={rate.isPending}>
                Mark as wrong
              </Button>
              {q.rating === -1 && (
                <Button disabled={rate.isPending} onClick={() => rate.mutate({ rating: 0, comment: null })}>
                  Remove rating
                </Button>
              )}
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
