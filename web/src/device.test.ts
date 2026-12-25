import { expect, test } from "vitest";
import { HttpError, type Slice } from "./api";
import { Device, toBatches, type Batch } from "./device";

const batch = (n: number): Batch => ({ until: n, readings: [{ n }] });
const noPause = () => Promise.resolve();
const settled = () => new Promise((done) => setTimeout(done, 5));

test("readings are rebuilt exactly and grouped by hour", () => {
  const slice: Slice = {
    reported_start: "",
    reported_end: "",
    scale: 10_000,
    signals: ["a", "b", "c", "d", "e", "f", "current", "loaded"],
    first: 3590,
    steps: [0, 10, 7200],
    values: [...Array(6).fill([1, 2, 3]), [425, 0, 58_300], [10_000, 0, 10_000]],
  };
  const batches = toBatches(slice);
  expect(batches.map((b) => b.readings.length)).toEqual([1, 1, 1]);
  expect(batches[0]!.readings[0]).toMatchObject({
    ts: "1970-01-01T00:59:50.000Z",
    current: 0.0425,
    loaded: 1,
  });
  expect(batches[2]!.until).toBe(10_800_000);
});

test("batches wait while the device is offline and go out in order afterwards", async () => {
  const sent: unknown[] = [];
  const device = new Device(async (r) => sent.push(r[0]!.n), () => {}, () => {}, noPause);
  device.setOnline(false);
  [1, 2, 3].forEach((n) => device.record(batch(n)));
  await settled();
  expect(sent).toEqual([]);
  device.setOnline(true);
  await settled();
  expect(sent).toEqual([1, 2, 3]);
  expect(device.waiting).toEqual([]);
});

test("a batch that failed is sent again before the next one", async () => {
  const answers = [new Error("network"), new HttpError(503, "busy")];
  const sent: unknown[] = [];
  const device = new Device(
    async (r) => {
      sent.push(r[0]!.n);
      const problem = answers.shift();
      if (problem) throw problem;
    },
    () => {},
    () => {},
    noPause,
  );
  device.record(batch(1));
  device.record(batch(2));
  await settled();
  expect(sent).toEqual([1, 1, 1, 2]);
});

test("it stops and says why when the service refuses for good", async () => {
  const reasons: string[] = [];
  const refuse = async () => {
    throw new HttpError(401, "Unknown key");
  };
  const device = new Device(refuse, () => {}, (reason) => reasons.push(reason), noPause);
  device.record(batch(1));
  await settled();
  expect(reasons).toEqual(["Unknown key"]);
  expect(device.waiting).toHaveLength(1);
});
