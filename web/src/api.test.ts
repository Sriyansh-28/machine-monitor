import { expect, test } from "vitest";
import { HttpError, whenAwake } from "./api";

const noPause = () => Promise.resolve();

test("the host's 502 while it wakes the service is tried again", async () => {
  const answers = [new HttpError(502, "Bad gateway"), new HttpError(502, "Bad gateway")];
  const ask = async () => {
    const problem = answers.shift();
    if (problem) throw problem;
    return "awake";
  };
  expect(await whenAwake(ask, noPause)).toBe("awake");
});

test("a service that never wakes is reported, and a real answer is not asked for twice", async () => {
  for (const [status, expected] of [[502, 6], [503, 1]] as const) {
    let asked = 0;
    const ask = async () => {
      asked += 1;
      throw new HttpError(status, "No");
    };
    await expect(whenAwake(ask, noPause)).rejects.toThrow("No");
    expect(asked).toBe(expected);
  }
});
