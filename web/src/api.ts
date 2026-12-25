/** Calls to the service. The device and the operator each use their own key. */

export type Demo = { device_id: number; device_key: string; operator_key: string };
export type Minute = { minute: string; score: number | null };
export type Chart = { opens_above: number; closes_below: number; minutes: Minute[] };
export type Reason = { signal: string; value: number; normal: number; share: number };
export type HistoryEvent = { at: string; actor: string; action: string; note: string };
export type Alert = {
  id: number;
  cause: "failing" | "quiet";
  status: "open" | "acknowledged" | "resolved";
  opened_at: string;
  ended_at: string | null;
  detector: string | null;
  details: { score: number; opens_above: number; reasons: Reason[] };
  history: HistoryEvent[];
};
/** Three days of readings, one list per signal, as whole numbers in steps of 1/scale. */
export type Slice = {
  reported_start: string;
  reported_end: string;
  scale: number;
  signals: string[];
  first: number;
  steps: number[];
  values: number[][];
};

export class HttpError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function call<T>(path: string, key?: string, body?: unknown): Promise<T> {
  const response = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: {
      ...(key && { Authorization: `Bearer ${key}` }),
      ...(body !== undefined && { "Content-Type": "application/json" }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    const detail = problem?.detail;
    throw new HttpError(
      response.status,
      typeof detail === "string" ? detail : `The service answered ${response.status}`,
    );
  }
  return response.json();
}

const TRIES = 6;

/** The free host stops an idle service. While it starts again, the host may answer 502 for it. */
export async function whenAwake<T>(
  ask: () => Promise<T>,
  pause = () => new Promise((done) => setTimeout(done, 3000)),
): Promise<T> {
  for (let attempt = 1; ; attempt += 1) {
    try {
      return await ask();
    } catch (error) {
      const waking = error instanceof HttpError && error.status === 502;
      if (!waking || attempt === TRIES) throw error;
      await pause();
    }
  }
}

export const startDemo = () => whenAwake(() => call<Demo>("/v1/demo", undefined, {}));
export const loadSlice = (failure: number) =>
  whenAwake(() => call<Slice>(`/demo/failure-${failure}.json`));
export const sendReadings = (key: string, readings: object[]) =>
  call<object>("/v1/readings", key, { readings });
export const getScores = (demo: Demo, after?: string) =>
  call<Chart>(
    `/v1/devices/${demo.device_id}/scores${after ? `?after=${encodeURIComponent(after)}` : ""}`,
    demo.operator_key,
  );
export const getAlerts = (demo: Demo) => call<Alert[]>("/v1/alerts", demo.operator_key);
export const actOnAlert = (demo: Demo, id: number, action: "acknowledge" | "resolve", note: string) =>
  call<Alert>(`/v1/alerts/${id}/${action}`, demo.operator_key, { note });
