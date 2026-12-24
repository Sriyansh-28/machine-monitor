import { useState } from "react";
import { actOnAlert, type Alert, type Demo } from "./api";
import { comparedWith, dayTime, percent, signalName, signalValue } from "./format";

const STATUS = { open: "Open", acknowledged: "Acknowledged", resolved: "Resolved" };

type Props = { alert: Alert; demo: Demo; reportedStart: string; onChange: () => void };

export function AlertCard({ alert, demo, reportedStart, onChange }: Props) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const { details } = alert;

  async function act(action: "acknowledge" | "resolve") {
    setBusy(true);
    setProblem("");
    try {
      await actOnAlert(demo, alert.id, action, note);
      setNote("");
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "That did not work");
    }
    onChange();
    setBusy(false);
  }

  return (
    <article className={`alert ${alert.status}`}>
      <header>
        <h2>
          <span className="status">
            <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
              {alert.status === "resolved" ? (
                <path d="M3 8.5l3.2 3.2L13 5" />
              ) : (
                <path d="M8 2.5v7M8 12.6v.4" />
              )}
            </svg>
            {STATUS[alert.status]}
          </span>
          The compressor may be leaking air
        </h2>
        <p>
          Opened {dayTime(alert.opened_at)}, {comparedWith(alert.opened_at, reportedStart)}.
          {alert.ended_at && ` Back to normal ${dayTime(alert.ended_at)}.`}
        </p>
      </header>
      <div className="columns">
        <section>
          <h3>Why it opened</h3>
          <p>
            The compressor was under load for {percent(details.score)} of the last four hours. The
            limit is {percent(details.opens_above)}.
          </p>
          <table>
            <thead>
              <tr>
                <th>Last four hours</th>
                <th>Then</th>
                <th>Normal</th>
              </tr>
            </thead>
            <tbody>
              {details.reasons.map((reason) => (
                <tr key={reason.signal}>
                  <td>
                    {signalName(reason.signal)}
                    {reason.share > 0 && <small> triggered the alert</small>}
                  </td>
                  <td>{signalValue(reason.signal, reason.value)}</td>
                  <td>{signalValue(reason.signal, reason.normal)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="fine">
            Normal is the average for February 2020. Decided by <code>{alert.detector}</code>.
          </p>
        </section>
        <section>
          <h3>What happened to it</h3>
          <ol className="history">
            {alert.history.map((event, index) => (
              <li key={index}>
                <strong>{event.actor === "system" ? "System" : event.actor}</strong> {event.action}{" "}
                it{event.note && <>: {event.note}</>}
              </li>
            ))}
          </ol>
          {alert.status !== "resolved" && (
            <form onSubmit={(event) => event.preventDefault()}>
              <label htmlFor="note">Note (optional)</label>
              <input
                id="note"
                value={note}
                maxLength={500}
                placeholder="Sending someone to look at the seals"
                onChange={(event) => setNote(event.target.value)}
              />
              <div className="buttons">
                {alert.status === "open" && (
                  <button className="primary" disabled={busy} onClick={() => act("acknowledge")}>
                    Acknowledge
                  </button>
                )}
                <button disabled={busy} onClick={() => act("resolve")}>
                  Resolve
                </button>
              </div>
            </form>
          )}
          {problem && <p role="alert">{problem}</p>}
        </section>
      </div>
    </article>
  );
}
