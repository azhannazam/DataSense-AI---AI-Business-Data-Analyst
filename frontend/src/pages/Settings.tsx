import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useState } from "react";

import { api } from "../api/client";
import { Badge, Button, ErrorBanner, Field, Modal, PageHeader, Spinner, Tabs, useToast } from "../components/ui";
import { useUser } from "../hooks/useUser";
import { formatWhen } from "../lib/format";
import type { User } from "../types";

type Values = Record<string, number | string | boolean>;

const GROUPS: { title: string; fields: [key: string, label: string, hint: string][] }[] = [
  {
    title: "AI model",
    fields: [
      ["model_name", "Model", "An Ollama model already installed on this computer."],
      [
        "narrative_enabled",
        "Let the model choose what a summary says",
        "Off always uses the standard sentence, which is faster.",
      ],
      ["max_repair_attempts", "Repair attempts", "How often failed SQL is sent back for correction."],
      ["schema_max_columns", "Columns described to the model", "Wider tables are trimmed to the relevant columns."],
      [
        "schema_distinct_values_max",
        "Category values listed",
        "Text columns with at most this many values list them all.",
      ],
    ],
  },
  {
    title: "Query limits",
    fields: [
      ["max_result_rows", "Maximum result rows", "Longer results are cut and marked as truncated."],
      ["display_rows", "Rows sent with an answer", "More rows load page by page."],
      ["query_timeout_seconds", "Query timeout (seconds)", "Slower queries are stopped."],
      ["max_sql_length", "Maximum SQL length", "In characters."],
    ],
  },
  {
    title: "Anomaly detection",
    fields: [
      ["outlier_mad_threshold", "Outlier threshold", "Modified z-score. Lower finds more."],
      ["timeseries_threshold", "Time-series threshold", "Robust z-score against the local baseline."],
      ["iqr_multiplier", "IQR multiplier", "Used when most values are identical."],
      ["min_points_for_detection", "Minimum values", "Columns with fewer values are skipped."],
      ["rare_category_max_share", "Rare category share", "Labels rarer than this are compared with common ones."],
      ["multivariate_enabled", "Isolation Forest", "Looks at all measures together. Slower."],
      ["auto_scan_on_import", "Scan after import", "Runs the detectors on every new dataset."],
    ],
  },
  {
    title: "Import",
    fields: [
      ["auto_confirm_clean_imports", "Skip review for clean files", "Files with any warning always ask for review."],
    ],
  },
];

/** Numbers stay text while typing ("1.0" on the way to "1.05") and are converted once, on save. */
export const toPayload = (edits: Values, current: Values): Values =>
  Object.fromEntries(Object.entries(edits).map(([k, v]) => [k, typeof current[k] === "number" ? Number(v) : v]));

export function SettingsPage() {
  const me = useUser().data!;
  const admin = me.role === "admin";
  const tabs: [string, string, () => ReactNode][] = [
    ["account", "Your account", () => <Account />],
    ...(admin
      ? ([
          ["limits", "Model and limits", () => <Limits />],
          ["users", "Users", () => <UserList me={me} />],
          ["audit", "Audit log", () => <Audit />],
        ] as [string, string, () => ReactNode][])
      : []),
  ];
  const [tab, setTab] = useState(admin ? "limits" : "account");
  return (
    <>
      <PageHeader title="Settings" />
      <div className="mb-5">
        <Tabs label="Settings" value={tab} onChange={setTab} items={tabs.map(([key, label]) => [key, label])} />
      </div>
      <div role="tabpanel">{tabs.find(([key]) => key === tab)?.[2]()}</div>
    </>
  );
}

function Account() {
  const toast = useToast();
  const [form, setForm] = useState({ current_password: "", new_password: "" });
  const save = useMutation({
    mutationFn: () => api.post("/auth/password", form),
    onSuccess: () => {
      setForm({ current_password: "", new_password: "" });
      toast("Password changed. Other devices were signed out.");
    },
  });
  return (
    <form
      className="panel max-w-md space-y-4 p-5"
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <h2 className="font-semibold">Change password</h2>
      <ErrorBanner error={save.error} />
      <Field label="Current password">
        {(id) => (
          <input
            id={id}
            className="input"
            type="password"
            autoComplete="current-password"
            required
            value={form.current_password}
            onChange={(e) => setForm({ ...form, current_password: e.target.value })}
          />
        )}
      </Field>
      <Field label="New password" hint="At least 10 characters.">
        {(id) => (
          <input
            id={id}
            className="input"
            type="password"
            autoComplete="new-password"
            minLength={10}
            required
            value={form.new_password}
            onChange={(e) => setForm({ ...form, new_password: e.target.value })}
          />
        )}
      </Field>
      <Button type="submit" variant="primary" busy={save.isPending}>
        Change password
      </Button>
    </form>
  );
}

function Limits() {
  const client = useQueryClient();
  const toast = useToast();
  const query = useQuery({ queryKey: ["settings"], queryFn: () => api.get<Values>("/settings") });
  const [edits, setEdits] = useState<Values>({});
  const save = useMutation({
    mutationFn: () => api.put<Values>("/settings", toPayload(edits, query.data!)),
    onSuccess: (values) => {
      client.setQueryData(["settings"], values);
      void client.invalidateQueries({ queryKey: ["health"] });
      setEdits({});
      toast("Settings saved");
    },
  });
  if (query.isPending) return <Spinner />;
  if (!query.data) return <ErrorBanner error={query.error} />;
  const values = { ...query.data, ...edits };
  return (
    <form
      className="space-y-5"
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      {GROUPS.map((group) => (
        <fieldset key={group.title} className="panel p-5">
          <legend className="float-left mb-4 w-full font-semibold">{group.title}</legend>
          <div className="clear-both grid grid-cols-1 gap-x-8 gap-y-5 md:grid-cols-2 xl:grid-cols-3">
            {group.fields.map(([key, label, hint]) => {
              const value = values[key];
              if (typeof value === "boolean")
                return (
                  <label key={key} className="flex cursor-pointer items-start gap-3">
                    <input
                      type="checkbox"
                      className="mt-1 size-4.5 accent-brand"
                      checked={value}
                      onChange={(e) => setEdits({ ...edits, [key]: e.target.checked })}
                    />
                    <span>
                      <span className="block text-sm font-medium">{label}</span>
                      <span className="text-sm text-muted">{hint}</span>
                    </span>
                  </label>
                );
              const numeric = typeof query.data[key] === "number";
              return (
                <Field key={key} label={label} hint={hint}>
                  {(id) => (
                    <input
                      id={id}
                      className="input tabular"
                      type={numeric ? "number" : "text"}
                      step="any"
                      required
                      value={String(value)}
                      onChange={(e) =>
                        setEdits({
                          ...edits,
                          [key]: e.target.value,
                        })
                      }
                    />
                  )}
                </Field>
              );
            })}
          </div>
        </fieldset>
      ))}
      <ErrorBanner error={save.error} />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" busy={save.isPending} disabled={!Object.keys(edits).length}>
          Save settings
        </Button>
        {Object.keys(edits).length > 0 && <Button onClick={() => setEdits({})}>Discard changes</Button>}
      </div>
    </form>
  );
}

function UserList({ me }: { me: User }) {
  const client = useQueryClient();
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const query = useQuery({ queryKey: ["users"], queryFn: () => api.get<{ items: User[] }>("/users") });
  const patch = useMutation({
    mutationFn: ({ id, ...body }: Partial<User> & { id: number }) => api.patch(`/users/${id}`, body),
    onSuccess: () => {
      toast("User updated");
      void client.invalidateQueries({ queryKey: ["users"] });
    },
  });
  return (
    <div className="space-y-4">
      <ErrorBanner error={query.error ?? patch.error} />
      <Button onClick={() => setAdding(true)}>Add user</Button>
      <div className="panel relative overflow-x-auto">
        <table className="w-full min-w-[40rem] text-left">
          <thead className="border-b border-line text-sm text-muted">
            <tr>
              {["Name", "Role", "Last sign-in", "Status", ""].map((h) => (
                <th key={h} scope="col" className="px-4 py-2.5 font-medium">
                  {h || <span className="sr-only">Actions</span>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {query.data?.items.map((u) => (
              <tr key={u.id} className="border-b border-line last:border-0">
                <td className="px-4 py-2.5">
                  {u.display_name} <span className="text-muted">({u.username})</span>
                </td>
                <td className="px-4 py-2.5">
                  <select
                    aria-label={`Role of ${u.username}`}
                    className="input max-w-36"
                    value={u.role}
                    onChange={(e) => patch.mutate({ id: u.id, role: e.target.value as User["role"] })}
                  >
                    <option value="admin">Admin</option>
                    <option value="analyst">Analyst</option>
                  </select>
                </td>
                <td className="px-4 py-2.5">{formatWhen(u.last_login_at)}</td>
                <td className="px-4 py-2.5">
                  <Badge tone={u.is_active ? "brand" : "neutral"}>{u.is_active ? "Active" : "Disabled"}</Badge>
                </td>
                <td className="px-4 py-2.5 text-right">
                  {u.id !== me.id && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => patch.mutate({ id: u.id, is_active: !u.is_active })}
                    >
                      {u.is_active ? "Disable" : "Enable"}
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {adding && <AddUser onClose={() => setAdding(false)} />}
    </div>
  );
}

function AddUser({ onClose }: { onClose: () => void }) {
  const client = useQueryClient();
  const toast = useToast();
  const [form, setForm] = useState({ username: "", display_name: "", password: "", role: "analyst" });
  const add = useMutation({
    mutationFn: () => api.post<User>("/users", form),
    onSuccess: (u) => {
      toast(`Added ${u.display_name}`);
      void client.invalidateQueries({ queryKey: ["users"] });
      onClose();
    },
  });
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) =>
    setForm({ ...form, [key]: e.target.value });
  return (
    <Modal title="Add user" onClose={onClose}>
      <form
        className="space-y-4"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          add.mutate();
        }}
      >
        <ErrorBanner error={add.error} />
        <Field label="Name">
          {(id) => (
            <input id={id} className="input" required value={form.display_name} onChange={set("display_name")} />
          )}
        </Field>
        <Field label="Username" hint="3 to 40 letters, digits, dots, dashes or underscores.">
          {(id) => (
            <input
              id={id}
              className="input"
              required
              autoCapitalize="none"
              pattern="[A-Za-z0-9_.\-]{3,40}"
              value={form.username}
              onChange={set("username")}
            />
          )}
        </Field>
        <Field label="Password" hint="At least 10 characters. They can change it later.">
          {(id) => (
            <input
              id={id}
              className="input"
              type="password"
              autoComplete="new-password"
              minLength={10}
              required
              value={form.password}
              onChange={set("password")}
            />
          )}
        </Field>
        <Field label="Role" hint="Admins also manage users, settings and evaluations.">
          {(id) => (
            <select id={id} className="input" value={form.role} onChange={set("role")}>
              <option value="analyst">Analyst</option>
              <option value="admin">Admin</option>
            </select>
          )}
        </Field>
        <Button type="submit" variant="primary" busy={add.isPending}>
          Add user
        </Button>
      </form>
    </Modal>
  );
}

interface AuditPage {
  items: {
    id: number;
    occurred_at: string;
    actor: string;
    action: string;
    entity_type: string;
    entity_id: number | null;
    detail: unknown;
  }[];
  total: number;
  page_size: number;
  first_broken_entry: number | null;
}

function Audit() {
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: ["audit", page],
    queryFn: () => api.get<AuditPage>(`/audit?page=${page}`),
    placeholderData: (p) => p,
  });
  if (query.isPending) return <Spinner />;
  if (!query.data) return <ErrorBanner error={query.error} />;
  const pages = Math.max(1, Math.ceil(query.data.total / query.data.page_size));
  return (
    <div className="space-y-4">
      {query.data.first_broken_entry === null ? (
        <p className="text-muted">Integrity check passed: every entry matches the hash chain.</p>
      ) : (
        <ErrorBanner
          error={`Integrity check failed at entry ${query.data.first_broken_entry}. The log was altered outside the app.`}
        />
      )}
      <div className="panel relative overflow-x-auto">
        <table className="w-full min-w-[44rem] text-left text-sm">
          <thead className="border-b border-line text-muted">
            <tr>
              {["Time", "Who", "Action", "Item", "Detail"].map((h) => (
                <th key={h} scope="col" className="px-4 py-2.5 font-medium">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {query.data.items.map((a) => (
              <tr key={a.id} className="border-b border-line last:border-0">
                <td className="px-4 py-2 whitespace-nowrap">{formatWhen(a.occurred_at)}</td>
                <td className="px-4 py-2">{a.actor}</td>
                <td className="px-4 py-2">{a.action.toLowerCase().replaceAll("_", " ")}</td>
                <td className="px-4 py-2">
                  {a.entity_type} {a.entity_id}
                </td>
                <td className="px-4 py-2 font-mono text-xs break-all text-muted">
                  {a.detail ? JSON.stringify(a.detail) : ""}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex items-center gap-3">
        <Button size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>
          Newer
        </Button>
        <span className="text-sm text-muted">
          Page {page} of {pages}
        </span>
        <Button size="sm" disabled={page >= pages} onClick={() => setPage(page + 1)}>
          Older
        </Button>
      </div>
    </div>
  );
}
