import { useCallback, useEffect, useRef, useState } from "react";
import score from "../../results/score.json";
import { AlertCard } from "./AlertCard";
import {
  getAlerts,
  getScores,
  loadSlice,
  sendReadings,
  startDemo,
  type Alert,
  type Demo,
  type Minute,
} from "./api";
import { Chart } from "./Chart";
import { Device, toBatches } from "./device";
import { comparedWith, day, dayTime } from "./format";

const REPLAY_MS = 55_000;
const DAY = 86_400_000;
const FAILURES = score.rule.failures.map((failure) => ({
  number: failure.failure,
  start: `${failure.reported_start.replace(" ", "T")}:00Z`,
  end: `${failure.reported_end.replace(" ", "T")}:00Z`,
  opened: failure.opened_at && `${failure.opened_at.replace(" ", "T")}:00Z`,
}));
type Failure = (typeof FAILURES)[number];
const LATE = FAILURES.filter((row) => row.opened && row.opened > row.start).length;

/** The same three days that training/demo.py cuts out: 52 hours before the reported start. */
const windowOf = (failure: Failure) => {
  const from = Date.parse(failure.start) - 52 * 3_600_000;
  return { from, to: from + 3 * DAY };
};

type Phase = "ready" | "starting" | "playing" | "done";

export function App() {
  const [failure, setFailure] = useState(FAILURES[2]!);
  const [phase, setPhase] = useState<Phase>("ready");
  const [demo, setDemo] = useState<Demo | null>(null);
  const [minutes, setMinutes] = useState<Minute[]>([]);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [clock, setClock] = useState<number | null>(null);
  const [online, setOnline] = useState(true);
  const [waiting, setWaiting] = useState(0);
  const [problem, setProblem] = useState("");
  const device = useRef<Device | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const latest = useRef<string | undefined>(undefined);
  const refreshing = useRef(false);

  useEffect(() => () => window.clearInterval(timer.current), []);

  /** Ask only for the minutes we don't have yet. */
  const refresh = useCallback(async (from: Demo) => {
    if (refreshing.current) return;
    refreshing.current = true;
    try {
      const [chart, current] = await Promise.all([getScores(from, latest.current), getAlerts(from)]);
      if (chart.minutes.length) {
        latest.current = chart.minutes[chart.minutes.length - 1]!.minute;
        setMinutes((known) => [...known, ...chart.minutes]);
      }
      setAlerts(current);
    } catch {
      // The next batch asks again.
    } finally {
      refreshing.current = false;
    }
  }, []);

  function stop(reason: string) {
    window.clearInterval(timer.current);
    setProblem(reason);
    setPhase("ready");
  }

  async function replay() {
    window.clearInterval(timer.current);
    setPhase("starting");
    setProblem("");
    setMinutes([]);
    setAlerts([]);
    setClock(null);
    setOnline(true);
    latest.current = undefined;
    try {
      const [visitor, slice] = await Promise.all([startDemo(), loadSlice(failure.number)]);
      const batches = toBatches(slice);
      const player = new Device(
        (readings) => sendReadings(visitor.device_key, readings),
        () => {
          setWaiting(player.waiting.length);
          void refresh(visitor);
        },
        stop,
      );
      device.current = player;
      setDemo(visitor);
      setPhase("playing");
      let next = 0;
      timer.current = window.setInterval(() => {
        const batch = batches[next++];
        if (batch) {
          setClock(batch.until);
          player.record(batch);
        } else if (player.waiting.length === 0) {
          window.clearInterval(timer.current);
          void refresh(visitor).then(() => setPhase("done"));
        }
      }, REPLAY_MS / batches.length);
    } catch (error) {
      stop(error instanceof Error ? error.message : "The demo could not start");
    }
  }

  function plug(connected: boolean) {
    setOnline(connected);
    device.current?.setOnline(connected);
  }

  const running = phase === "starting" || phase === "playing";
  const shown = windowOf(failure);
  return (
    <>
      <main>
        <h1>Watch a real machine start to fail</h1>
        <p className="lead">
          These readings come from the air compressor of a metro train. Press the button and your
          browser plays the device: it sends three days of readings in about a minute, and the
          service decides when to open an alert.
        </p>

        <fieldset disabled={running}>
          <legend>Pick one of the four reported air leaks</legend>
          {FAILURES.map((option) => (
            <label key={option.number}>
              <input
                type="radio"
                name="failure"
                checked={option.number === failure.number}
                onChange={() => {
                  setFailure(option);
                  setPhase("ready");
                  setMinutes([]);
                  setAlerts([]);
                  setClock(null);
                }}
              />
              {day(option.start)} 2020
            </label>
          ))}
        </fieldset>

        <div className="controls">
          <button className="primary" onClick={replay} disabled={running}>
            {phase === "starting" ? "Starting" : phase === "done" ? "Replay again" : "Replay a failure"}
          </button>
          <button onClick={() => plug(!online)} disabled={phase !== "playing"}>
            {online ? "Unplug the device" : "Plug it back in"}
          </button>
          <p role="status">{describe(phase, clock, online, waiting)}</p>
        </div>
        {problem && <p role="alert">{problem}</p>}

        <h2 className="chart-title">Share of the last four hours spent under load</h2>
        <Chart
          {...shown}
          reported={{ start: Date.parse(failure.start), end: Date.parse(failure.end) }}
          minutes={minutes}
          limits={{ opens: score.rule.open_above, closes: score.rule.close_below }}
          alerts={alerts}
        />

        {demo &&
          alerts.map((alert) => (
            <AlertCard
              key={alert.id}
              alert={alert}
              demo={demo}
              reportedStart={failure.start}
              onChange={() => void refresh(demo)}
            />
          ))}
      </main>

      <section className="results">
        <h2>How it did on all four</h2>
        <table>
          <thead>
            <tr>
              <th>Reported failure</th>
              <th>Alert opened</th>
            </tr>
          </thead>
          <tbody>
            {FAILURES.map((row) => (
              <tr key={row.number}>
                <td>{dayTime(row.start)}</td>
                <td>{row.opened ? comparedWith(row.opened, row.start) : "Missed"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p>
          Outside those four, it raised {score.rule.false_alarms} false alarms in{" "}
          {score.rule.weeks_judged} weeks of data. {LATE} of the 4 alerts came after the failure had
          begun, so this spots a failure early on. It does not predict one.
        </p>
        <p>
          A simple rule makes the decision. A statistical model caught the same four failures but
          raised {score.model.false_alarms} false alarms, so the rule is the one running here.
        </p>
      </section>

      <footer>
        <p>
          <a href="https://github.com/Sriyansh-28/machine-monitor">Code, tests and limits</a>
        </p>
        <p>
          Data: Davari, Veloso, Ribeiro and Gama (2021),{" "}
          <a href="https://doi.org/10.24432/C5VW3R">MetroPT-3</a>, UCI Machine Learning Repository,{" "}
          <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>. Cut into three-day
          parts. Your private demo device is deleted after two hours.
        </p>
      </footer>
    </>
  );
}

function describe(phase: Phase, clock: number | null, online: boolean, waiting: number): string {
  if (phase === "ready") return "";
  if (phase === "starting") return "Setting up a private device for you";
  if (phase === "done") return "All readings have arrived";
  const at = clock ? dayTime(clock) : "";
  const kept = `${waiting} ${waiting === 1 ? "batch" : "batches"} kept on the device`;
  if (!online) return `${at}. Unplugged: ${kept}`;
  return waiting > 2 ? `${at}. Catching up: ${kept}` : at;
}
