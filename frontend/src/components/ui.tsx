import { AlertTriangle, CheckCircle2, Loader2, X } from "lucide-react";
import {
  createContext,
  type ButtonHTMLAttributes,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";

import { ApiError } from "../api/client";

export const cx = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(" ");

type Variant = "primary" | "secondary" | "ghost" | "danger";
const VARIANTS: Record<Variant, string> = {
  primary: "bg-brand text-white hover:bg-brand-dark disabled:bg-[#8fb3a9]",
  secondary: "bg-white text-ink border border-[#b4c0ba] hover:bg-wash disabled:text-muted",
  ghost: "text-muted hover:bg-wash hover:text-ink disabled:opacity-50",
  danger: "bg-bad text-white hover:bg-[#8a2617] disabled:opacity-60",
};

export function Button({
  variant = "secondary",
  size = "md",
  busy,
  className,
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: "sm" | "md"; busy?: boolean }) {
  return (
    <button
      type="button"
      {...rest}
      disabled={rest.disabled || busy}
      className={cx(
        "inline-flex shrink-0 items-center justify-center gap-2 rounded-[0.45rem] font-medium whitespace-nowrap transition-colors",
        size === "sm" ? "min-h-9 px-3 text-sm" : "min-h-10 px-4",
        VARIANTS[variant],
        className,
      )}
    >
      {busy && <Loader2 size={16} className="animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

export function IconButton({
  label,
  children,
  className,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      {...rest}
      className={cx(
        "inline-grid size-10 shrink-0 place-items-center rounded-[0.45rem] text-muted transition-colors hover:bg-wash hover:text-ink disabled:opacity-40 md:size-9",
        className,
      )}
    >
      {children}
    </button>
  );
}

export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: (id: string) => ReactNode;
}) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-medium">
        {label}
      </label>
      {children(id)}
      {hint && <p className="mt-1 text-sm text-muted">{hint}</p>}
    </div>
  );
}

const TONES = {
  neutral: "bg-wash text-muted",
  brand: "bg-brand-soft text-brand-dark",
  warn: "bg-warn-soft text-warn",
  bad: "bg-bad-soft text-bad",
};
export type Tone = keyof typeof TONES;

export function Badge({ tone = "neutral", title, children }: { tone?: Tone; title?: string; children: ReactNode }) {
  return (
    <span
      title={title}
      className={cx(
        "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap",
        TONES[tone],
      )}
    >
      {children}
    </span>
  );
}

export function Spinner({ label = "Loading…" }: { label?: string }) {
  return (
    <div role="status" className="flex items-center gap-2 p-6 text-muted">
      <Loader2 size={18} className="animate-spin" aria-hidden /> {label}
    </div>
  );
}

export function Progress({ value, label }: { value: number; label: string }) {
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuenow={Math.round(value * 100)}
      aria-valuemin={0}
      aria-valuemax={100}
      className="h-1.5 overflow-hidden rounded-full bg-wash"
    >
      <div
        className="h-full bg-brand transition-[width] duration-300"
        style={{ width: `${Math.max(4, value * 100)}%` }}
      />
    </div>
  );
}

export function EmptyState({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="panel flex flex-col items-center gap-2 px-6 py-12 text-center">
      <h2 className="text-lg font-semibold">{title}</h2>
      {children && <div className="max-w-prose text-muted">{children}</div>}
      {action && <div className="mt-3">{action}</div>}
    </div>
  );
}

export const messageOf = (error: unknown) =>
  error instanceof ApiError || error instanceof Error ? error.message : "Something went wrong.";

export function ErrorBanner({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  if (!error) return null;
  return (
    <div role="alert" className="flex items-start gap-3 rounded-[0.45rem] bg-bad-soft px-4 py-3 text-bad">
      <AlertTriangle size={18} className="mt-0.5 shrink-0" aria-hidden />
      <p className="min-w-0 flex-1 break-words">{typeof error === "string" ? error : messageOf(error)}</p>
      {onRetry && (
        <button type="button" onClick={onRetry} className="font-medium underline">
          Try again
        </button>
      )}
    </div>
  );
}

export function Modal({
  title,
  onClose,
  children,
  wide,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const dialog = ref.current;
    const opener = document.activeElement as HTMLElement | null;
    dialog?.showModal?.();
    return () => {
      dialog?.close?.();
      opener?.focus?.();
    };
  }, []);
  return (
    <dialog
      ref={ref}
      aria-labelledby={id}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onMouseDown={(e) => e.target === ref.current && onClose()}
      className={cx(
        "m-auto max-h-[90dvh] w-[calc(100vw-2rem)] overflow-auto rounded-[0.625rem] bg-panel p-0 text-ink shadow-xl backdrop:bg-ink/50",
        wide ? "max-w-3xl" : "max-w-md",
      )}
    >
      <div className="p-5">
        <div className="mb-4 flex items-start justify-between gap-4">
          <h2 id={id} className="pt-1 text-lg font-semibold">
            {title}
          </h2>
          <IconButton label="Close" onClick={onClose}>
            <X size={18} />
          </IconButton>
        </div>
        {children}
      </div>
    </dialog>
  );
}

export function Confirm({
  title,
  body,
  action,
  busy,
  error,
  onConfirm,
  onClose,
}: {
  title: string;
  body: string;
  action: string;
  busy?: boolean;
  error?: unknown;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <Modal title={title} onClose={onClose}>
      <p className="mb-5 text-muted">{body}</p>
      <ErrorBanner error={error} />
      <div className="mt-4 flex justify-end gap-2">
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="danger" busy={busy} onClick={onConfirm}>
          {action}
        </Button>
      </div>
    </Modal>
  );
}

const ToastContext = createContext<(message: string, bad?: boolean) => void>(() => {});
export const useToast = () => useContext(ToastContext);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<{ id: number; message: string; bad?: boolean }[]>([]);
  const next = useRef(0);
  const show = useCallback((message: string, bad?: boolean) => {
    const id = next.current++;
    setItems((list) => [...list, { id, message, bad }]);
    setTimeout(() => setItems((list) => list.filter((t) => t.id !== id)), bad ? 8000 : 4000);
  }, []);
  return (
    <ToastContext.Provider value={show}>
      {children}
      <div
        aria-live="polite"
        className="pointer-events-none fixed inset-x-4 bottom-20 z-50 flex flex-col items-center gap-2 md:bottom-6"
      >
        {items.map((t) => (
          <div
            key={t.id}
            className={cx(
              "flex items-center gap-2 rounded-[0.45rem] px-4 py-2.5 text-white shadow-lg",
              t.bad ? "bg-bad" : "bg-ink",
            )}
          >
            {t.bad ? <AlertTriangle size={16} aria-hidden /> : <CheckCircle2 size={16} aria-hidden />}
            {t.message}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function PageHeader({ title, sub, actions }: { title: ReactNode; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="mb-5 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div className="min-w-0">
        <h1 className="text-2xl font-semibold tracking-tight break-words">{title}</h1>
        {sub && <div className="mt-1 text-muted">{sub}</div>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </header>
  );
}

/** Button styling for links, which must stay links for keyboard and middle-click behaviour. */
export const linkButton = (variant: Variant = "secondary") =>
  cx(
    "inline-flex min-h-10 items-center justify-center gap-2 rounded-[0.45rem] px-4 font-medium whitespace-nowrap transition-colors",
    VARIANTS[variant],
  );

export function Tabs({
  label,
  value,
  items,
  onChange,
}: {
  label: string;
  value: string;
  items: [key: string, label: ReactNode][];
  onChange: (key: string) => void;
}) {
  return (
    <div
      role="tablist"
      aria-label={label}
      onKeyDown={(e) => {
        const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
        if (!step) return;
        const next = (items.findIndex(([key]) => key === value) + step + items.length) % items.length;
        onChange(items[next]![0]);
        (e.currentTarget.children[next] as HTMLElement).focus();
      }}
      className="flex gap-1 overflow-x-auto border-b border-line"
    >
      {items.map(([key, text]) => (
        <button
          key={key}
          type="button"
          role="tab"
          aria-selected={value === key}
          tabIndex={value === key ? 0 : -1}
          onClick={() => onChange(key)}
          className={cx(
            "min-h-11 border-b-2 px-3 whitespace-nowrap",
            value === key ? "border-brand font-medium" : "border-transparent text-muted hover:text-ink",
          )}
        >
          {text}
        </button>
      ))}
    </div>
  );
}
