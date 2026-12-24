import assert from "node:assert/strict";
import test from "node:test";
import {riskTailCells} from "../volab/web/research_view.js";
test("isolated downside excursions remain visible beside a small mean", () => {
  assert.deepEqual(riskTailCells({mean_return:-.01,worst_return:-.5,downside_5pct:-.2}),["-50.0%","-20.0%"]);
});
test("empty research and measured zero are distinct", () => {
  assert.deepEqual(riskTailCells({worst_return:null,downside_5pct:null}),["–","–"]);
  assert.deepEqual(riskTailCells({worst_return:0,downside_5pct:0}),["0.0%","0.0%"]);
});
