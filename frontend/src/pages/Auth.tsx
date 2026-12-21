import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { api } from "../api/client";
import { Button, ErrorBanner, Field, Spinner } from "../components/ui";
import { useUser } from "../hooks/useUser";
import type { User } from "../types";

/** Login, or first-run setup when no account exists yet. */
export function AuthPage() {
  const client = useQueryClient();
  const location = useLocation();
  const user = useUser();
  const setup = useQuery({
    queryKey: ["setup"],
    queryFn: () => api.get<{ needs_setup: boolean }>("/setup/status"),
  });
  const [form, setForm] = useState({ username: "", display_name: "", password: "" });
  const needsSetup = setup.data?.needs_setup ?? false;
  const submit = useMutation({
    mutationFn: () =>
      needsSetup
        ? api.post<User>("/setup/admin", form)
        : api.post<User>("/auth/login", { username: form.username, password: form.password }),
    onSuccess: (me) => {
      client.clear();
      client.setQueryData(["me"], me);
    },
  });
  if (user.data) return <Navigate to={(location.state as { from?: string } | null)?.from ?? "/datasets"} replace />;

  const set = (key: keyof typeof form) => (e: { target: { value: string } }) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  return (
    <main className="grid min-h-dvh md:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
      <section className="flex flex-col justify-between gap-10 bg-rail px-6 py-8 text-white md:p-12">
        <div className="flex items-center gap-3 text-lg font-semibold">
          <img src="/icon.svg" alt="" className="size-9" /> DataSense AI
        </div>
        <div className="max-w-md">
          <p className="text-2xl leading-snug font-medium text-balance md:text-4xl">
            Ask your spreadsheets a question. See the query behind every answer.
          </p>
          <p className="mt-4 text-rail-text">Files, queries and the AI model all stay on this computer.</p>
        </div>
        <span className="hidden md:block" />
      </section>
      <section className="flex items-start justify-center px-6 py-10 md:items-center">
        {setup.isPending ? (
          <Spinner />
        ) : (
          <form
            className="w-full max-w-sm space-y-4"
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              submit.mutate();
            }}
          >
            <h1 className="text-2xl font-semibold">{needsSetup ? "Create the administrator" : "Sign in"}</h1>
            {needsSetup && (
              <p className="text-muted">This is the first run. This account manages users, limits and evaluations.</p>
            )}
            <ErrorBanner error={submit.error ?? setup.error} />
            <Field label="Username">
              {(id) => (
                <input
                  id={id}
                  className="input"
                  autoComplete="username"
                  autoCapitalize="none"
                  required
                  value={form.username}
                  onChange={set("username")}
                />
              )}
            </Field>
            {needsSetup && (
              <Field label="Your name">
                {(id) => (
                  <input
                    id={id}
                    className="input"
                    autoComplete="name"
                    required
                    value={form.display_name}
                    onChange={set("display_name")}
                  />
                )}
              </Field>
            )}
            <Field label="Password" hint={needsSetup ? "At least 10 characters." : undefined}>
              {(id) => (
                <input
                  id={id}
                  className="input"
                  type="password"
                  required
                  minLength={needsSetup ? 10 : undefined}
                  autoComplete={needsSetup ? "new-password" : "current-password"}
                  value={form.password}
                  onChange={set("password")}
                />
              )}
            </Field>
            <Button type="submit" variant="primary" busy={submit.isPending} className="w-full">
              {needsSetup ? "Create account" : "Sign in"}
            </Button>
          </form>
        )}
      </section>
    </main>
  );
}
