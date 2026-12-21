import { ApiError, BASE, HEADERS, toError } from "./client";

export type StreamEvent = { event: string; data: Record<string, unknown> };

/** Splits complete server-sent events off the front of `buffer`. Comments (keep-alives) are dropped. */
export function takeEvents(buffer: string): { events: StreamEvent[]; rest: string } {
  const blocks = buffer.split("\n\n");
  const rest = blocks.pop() ?? "";
  const events: StreamEvent[] = [];
  for (const block of blocks) {
    const lines = block.split("\n");
    const name = lines.find((l) => l.startsWith("event: "))?.slice(7);
    const data = lines
      .filter((l) => l.startsWith("data: "))
      .map((l) => l.slice(6))
      .join("\n");
    if (name && data) events.push({ event: name, data: JSON.parse(data) as Record<string, unknown> });
  }
  return { events, rest };
}

/** Reads a server-sent event stream. EventSource cannot be used because questions are asked with POST. */
export async function stream(
  path: string,
  body: unknown,
  onEvent: (event: StreamEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  let reply: Response;
  try {
    reply = await fetch(BASE + path, {
      method: body ? "POST" : "GET",
      headers: body ? { ...HEADERS, "Content-Type": "application/json" } : HEADERS,
      body: body ? JSON.stringify(body) : undefined,
      signal,
    });
  } catch (error) {
    if (signal.aborted) return;
    throw new ApiError(0, "UNREACHABLE", "Cannot reach the server. Check that the laptop is on and connected.", [
      { code: "CAUSE", detail: String(error) },
    ]);
  }
  if (!reply.ok || !reply.body) throw await toError(reply);
  const reader = reply.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    const { events, rest } = takeEvents(buffer + value);
    buffer = rest;
    events.forEach(onEvent);
  }
}
