import test from "node:test";
import assert from "node:assert/strict";
import { classify, filterRows, loadWindow, needsAttention, reportCsv, sourceOf } from "../src/components/state-report.mjs";

const row = {
  id: "ab4fc36e-916b-4fd2-913d-010203040506",
  email: "example@example.test",
  status: "NEW",
  attempt: 1,
  source: "simulation",
  updated_at: "2026-10-01T15:00:00+03:00",
};
const start = Date.parse(row.updated_at);
const waiting = { ...row, id: "eb4fc36e-916b-4fd2-913d-010203040506", source: "live", email: "other@example.test" };

test("Old and current simulation and import statuses stay separate", () => {
  for (const status of ["READY", "SIMULATED"]) assert.equal(classify({ ...row, status }), "simulated");
  for (const status of ["READY", "IMPORTED"]) assert.equal(classify({ source: "gamestone", status }), "imported");
});

test("Mismatched and unverified results are not marked as completed", () => {
  for (const status of ["SIMULATED", "IMPORTED", "READY", "LIVE", "NEW_STATUS"]) {
    assert.equal(classify({ ...waiting, status }), "review");
  }
  assert.equal(classify({ ...row, status: "IMPORTED" }), "review");
  assert.equal(classify({ source: "gamestone", status: "SIMULATED" }), "review");
  assert.equal(classify({ source: null, status: "READY" }), "review");
  assert.equal(classify(null), "review");
});

test("Waiting hint applies only to active tasks and never writes the status back", () => {
  for (const status of ["NEW", "PENDING_EMAIL_CREATION", "PENDING_STEAM_CREATION", "PENDING_2FA_BINDING"]) {
    const task = Object.freeze({ ...waiting, status });
    assert.equal(classify(task, start + 299999), "working");
    assert.equal(classify(task, start + 300000), "review");
    assert.equal(needsAttention(task, start + 300000), true);
    assert.equal(task.status, status);
  }
  for (const status of ["FAILED_QUEUE", "FAILED_EMAIL_CREATION", "FAILED_STEAM_CREATION", "FAILED_2FA_BINDING"]) {
    assert.equal(classify({ ...row, status }, start + 400000), "failed");
  }
  assert.equal(needsAttention({ ...row, status: "SIMULATED" }, start + 400000), false);
});

test("Filters intersect, normalize input and export only the displayed rows", () => {
  const input = [row, waiting];
  const filtered = filterRows(input, { query: " OTher ", source: "live", result: "review" }, start + 300000);
  assert.deepEqual(filtered, [waiting]);
  assert.deepEqual(filterRows(input, { query: "AB4F" }, start), [row]);
  assert.deepEqual(filterRows(input, { result: "review" }, start), []);
  const csv = reportCsv(filtered, start + 300000);
  assert.ok(csv.includes(waiting.id));
  assert.ok(!csv.includes(row.id));
  assert.match(csv, /Внешняя задача;Проверить;1;2026-10-01T12:00:00.000Z/);
});

test("CSV has a strict allowlist, UTF-8 BOM, CRLF and no sensitive fields", () => {
  const csv = reportCsv([{
    ...row, status: "READY", password: "do-not-export", backup_email: "backup@example.test",
    steam_id: "123", ma_file: "private", steam_guard_r_code: "sensitive", nested: { token: "secret" },
  }], start);
  assert.equal(csv, "\uFEFFID;Источник;Результат;Попытка;Обновлено (UTC)\r\n" +
    row.id + ";Симуляция;Симуляция завершена;1;2026-10-01T12:00:00.000Z\r\n");
});

test("Invalid IDs abort the download. Raw formula input cannot become a cell", () => {
  for (const id of ["=1+1", row.id + "\n=2", null, "../sample"]) {
    assert.throws(() => reportCsv([{ ...row, id }]), /ID/);
  }
  for (const source of ["__proto__", "toString", "=1+1", null, "+cmd", "unknown"]) {
    const untrusted = { ...row, source, status: "+bad", attempt: "@bad", updated_at: "=1+2" };
    assert.equal(sourceOf(untrusted), "unknown");
    assert.equal(reportCsv([untrusted]).split("\r\n")[1], row.id + ";Источник неизвестен;Проверить;;");
  }
});

test("More than 500 rows, no duplicate IDs and exact end-of-list detection", async () => {
  const data = Array.from({ length: 550 }, (_, id) => ({ id }));
  const page = async (size, offset) => {
    assert.ok(size <= 500);
    return data.slice(offset, offset + size);
  };
  assert.deepEqual(await loadWindow(550, page), { items: data, more: false });
  assert.deepEqual(await loadWindow(500, page), { items: data.slice(0, 500), more: true });
  const shifted = async (size, offset) => {
    const startIndex = offset ? offset - 1 : 0;
    return data.slice(startIndex, startIndex + size);
  };
  assert.deepEqual(await loadWindow(500, shifted), { items: data.slice(0, 500), more: true });
  await assert.rejects(loadWindow(500, async size => data.slice(0, size)), /Повтор страницы/);
});
