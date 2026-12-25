/** The visitor's browser plays the device. It keeps every batch until the service confirms it,
 *  the same rule that the Python client for real devices follows. */

import { HttpError, type Slice } from "./api";

export type Reading = Record<string, number | string>;
export type Batch = { until: number; readings: Reading[] };

const ANALOG = 7; // the first seven signals are measurements, the rest are on or off

/** One batch per hour of readings. Hours without any readings give no batch. */
export function toBatches(slice: Slice): Batch[] {
  const batches: Batch[] = [];
  let second = slice.first;
  let hour = -1;
  slice.steps.forEach((step, row) => {
    second += step;
    const reading: Reading = { ts: new Date(second * 1000).toISOString() };
    slice.signals.forEach((name, column) => {
      const value = slice.values[column]![row]!;
      reading[name] = value / slice.scale;
      if (column >= ANALOG) reading[name] = value ? 1 : 0;
    });
    const thisHour = Math.floor(second / 3600);
    if (thisHour !== hour) batches.push({ until: 0, readings: [] });
    hour = thisHour;
    const batch = batches[batches.length - 1]!;
    batch.readings.push(reading);
    batch.until = second * 1000;
  });
  return batches;
}

type Send = (readings: Reading[]) => Promise<unknown>;

export class Device {
  readonly waiting: Batch[] = [];
  online = true;
  private sending = false;
  private failures = 0;

  constructor(
    private readonly send: Send,
    private readonly changed: () => void,
    private readonly gaveUp: (reason: string) => void,
    private readonly pause = (ms: number) => new Promise((done) => setTimeout(done, ms)),
  ) {}

  record(batch: Batch) {
    this.waiting.push(batch);
    this.changed();
    void this.flush();
  }

  setOnline(online: boolean) {
    this.online = online;
    this.changed();
    void this.flush();
  }

  /** Oldest first, one at a time. A batch leaves the queue only after the service has it. */
  async flush(): Promise<void> {
    if (this.sending) return;
    this.sending = true;
    try {
      while (this.online && this.waiting.length > 0) {
        try {
          await this.send(this.waiting[0]!.readings);
          this.waiting.shift();
          this.failures = 0;
          this.changed();
        } catch (error) {
          if (error instanceof HttpError && error.status < 500 && error.status !== 429) {
            this.gaveUp(error.message);
            return;
          }
          this.failures += 1;
          await this.pause(Math.min(30_000, 500 * 2 ** this.failures) * (0.5 + Math.random() / 2));
        }
      }
    } finally {
      this.sending = false;
    }
  }
}
