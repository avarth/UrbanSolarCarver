// The events of a run, over the service's WebSocket.
import type { FieldErrorReply } from "./client";

/**
 * The numbers and names of a warning, by name (report_issue in run_context.py): a count, a truth value, a name, or a rounded quantity
 * as the engine writes it.
 */
export type IssueValues = Readonly<Record<string, string | number | boolean | readonly string[]>>;

export type RunEvent =
  // criterion: the id of the criterion the stage belongs to; null for exporting and massing. An issue about a criterion's settings has its id too, with stage null.
  // study: in a simulation (stage "simulate"), the id of the study being run; absent in a pipeline run.
  | { type: "stage_progress"; stage: string | null; criterion: string | null; study?: string | null; done: number; total: number }
  | { type: "issue"; stage: string | null; criterion: string | null; study?: string | null; code: string; message: string; values?: IssueValues }     // stage null: raised before any stage began (the config loading); values absent: none
  | { type: "run_finished"; stages: string[]; files: string[] }
  | { type: "run_cancelled" }
  | { type: "run_failed"; error_type: string; message: string; field_errors: FieldErrorReply[]; values?: IssueValues }     // values: the names the app words the failure with; absent or empty: none
  // Made here, not sent by the service: the socket closed before the run's last event. The service refuses with
  // 4401 (token), 4403 (Host) or 4404 (unknown run) after accepting the connection; 1006 is a connection that dropped.
  | { type: "connection_lost"; code: number; reason: string };

const LAST_EVENT_TYPES = ["run_finished", "run_cancelled", "run_failed"];

/** Calls *onEvent* with every event of the run, from the first. The returned function stops the subscription. */
export function subscribeToRunEvents(runId: string, token: string, onEvent: (event: RunEvent) => void): () => void {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  const socket = new WebSocket(`${scheme}://${window.location.host}/api/runs/${encodeURIComponent(runId)}/events?token=${encodeURIComponent(token)}`);
  let stopped = false;
  let lastEventSeen = false;

  socket.onmessage = (message) => {
    if (stopped) return;
    const event = JSON.parse(message.data) as RunEvent;
    lastEventSeen = LAST_EVENT_TYPES.includes(event.type);
    onEvent(event);
  };
  socket.onclose = (closeEvent) => {
    if (stopped || lastEventSeen) return;
    onEvent({ type: "connection_lost", code: closeEvent.code, reason: closeEvent.reason });
  };

  return () => {
    stopped = true;
    socket.close();
  };
}
