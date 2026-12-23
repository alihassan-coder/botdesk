import { expect, test } from "@playwright/test";
import { MalformedTurnError, parseLocalTurn } from "../../src/local-agents/server-api";
import { localTurn } from "./helpers";

test("a turn's time limit is kept between 60 seconds and 24 hours", () => {
  const limit = (maxSeconds: number) => parseLocalTurn({ ...localTurn(), maxSeconds }).maxSeconds;
  expect(limit(3600)).toBe(3600);
  expect(limit(5)).toBe(60);
  expect(limit(1e12)).toBe(86_400); // past 2^31-1 ms, a timer would fire at once
  expect(limit(90.7)).toBe(90);
  for (const bad of [0, -1, Number.NaN, Number.POSITIVE_INFINITY]) expect(() => parseLocalTurn({ ...localTurn(), maxSeconds: bad }), String(bad)).toThrow(MalformedTurnError);
});

test("a turn says whether it was worked on before; a server that doesn't say so means no", () => {
  const { continues: _continues, ...older } = localTurn();
  expect(parseLocalTurn(older).continues).toBe(false);
  expect(parseLocalTurn({ ...localTurn(), continues: true }).continues).toBe(true);
});
