/** The readings have no time zone of their own, so everything is shown as UTC, unconverted. */

const parts = (options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", ...options });

const DAY = parts({ day: "numeric", month: "short" });
const TIME = parts({ hour: "2-digit", minute: "2-digit" });

export const day = (at: number | string) => DAY.format(new Date(at));
export const dayTime = (at: number | string) => `${day(at)}, ${TIME.format(new Date(at))}`;
export const percent = (share: number) => `${Math.round(100 * share)}%`;

/** "1 h 07 min after the reported start" */
export function comparedWith(at: string, start: string): string {
  const minutes = Math.round((Date.parse(at) - Date.parse(start)) / 60_000);
  const size = Math.abs(minutes);
  const hours = Math.floor(size / 60);
  const text = `${hours ? `${hours} h ` : ""}${String(size % 60).padStart(hours ? 2 : 1, "0")} min`;
  return `${text} ${minutes < 0 ? "before" : "after"} the reported start`;
}

/** What each input of the detector is called for a person, and how to write its value. */
const SIGNALS: Record<string, [name: string, unit: string]> = {
  under_load: ["Time under load", "%"],
  motor_on: ["Time with the motor running", "%"],
  TP2: ["Compressor pressure (TP2)", "bar"],
  TP3: ["Panel pressure (TP3)", "bar"],
  H1: ["Filter pressure (H1)", "bar"],
  DV_pressure: ["Dryer pressure (DV)", "bar"],
  Oil_temperature: ["Oil temperature", "°C"],
  Motor_current: ["Motor current", "A"],
};
export const signalName = (signal: string) => SIGNALS[signal]?.[0] ?? signal;
export function signalValue(signal: string, value: number): string {
  const unit = SIGNALS[signal]?.[1] ?? "";
  if (unit === "%") return percent(value);
  // Avoid "-0.0": pressure sensors read slightly below zero when there is no pressure.
  return `${(Math.round(value * 10) / 10 || 0).toFixed(1)} ${unit}`;
}
