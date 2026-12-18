const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const sources = {
  simulation: "Симуляция",
  gamestone: "Импорт Gamestone",
  live: "Внешняя задача",
  unknown: "Источник неизвестен",
};

export const results = {
  working: "В работе",
  review: "Проверить",
  simulated: "Симуляция завершена",
  imported: "Импортировано",
  failed: "Ошибка",
};

const inProgress = new Set(["NEW", "PENDING_EMAIL_CREATION", "PENDING_STEAM_CREATION", "PENDING_2FA_BINDING"]);
// A captcha waits for the operator. It is active, but the 5-minute hint does
// not apply — the task is simply paused, not stuck.
const paused = new Set(["WAITING_CAPTCHA"]);
const reviewAfterMs = 5 * 60 * 1000;

export function sourceOf(task) {
  const source = task?.source;
  return typeof source === "string" && Object.hasOwn(sources, source) ? source : "unknown";
}

// A long wait is an operator hint. Never write it back as a workflow state.
export function needsAttention(task, now = Date.now()) {
  if (!inProgress.has(task?.status)) return false;
  const updated = Date.parse(task.updated_at);
  return Number.isFinite(updated) && now - updated >= reviewAfterMs;
}

export function classify(task, now = Date.now()) {
  const status = task?.status;
  const source = sourceOf(task);
  if (typeof status !== "string") return "review";
  if (status.startsWith("FAILED_")) return "failed";
  if (source === "unknown") return "review";
  if (paused.has(status)) return "working";
  if (inProgress.has(status)) return needsAttention(task, now) ? "review" : "working";
  // Legacy READY meant different things depending on who created the row.
  if (source === "simulation" && (status === "SIMULATED" || status === "READY")) return "simulated";
  if (source === "gamestone" && (status === "IMPORTED" || status === "READY")) return "imported";
  return "review";
}

export function filterRows(rows, { query = "", source = "all", result = "all" }, now = Date.now()) {
  const search = query.trim().toLowerCase();
  return rows.filter(row =>
    (source === "all" || sourceOf(row) === source) &&
    (result === "all" || classify(row, now) === result) &&
    (!search || row.email.toLowerCase().includes(search) || row.id.toLowerCase().includes(search))
  );
}

function csvCell(value) {
  let s = String(value);

  const first = s[0];
  if (first !== undefined && "=+-@".includes(first)) s = `'${s}`;

  if (/[";\n\r]/.test(s) || /^\s|\s$/.test(s)) {
    return `"${s.replace(/"/g, '""')}"`;
  }
  return s;
}

function isValidId(id) {
  return typeof id === "string" && UUID_RE.test(id.trim());
}

function toUtc(at) {
  if (typeof at !== "string" || !/^\d{4}-\d{2}-\d{2}T/.test(at)) return "";
  const date = new Date(at);
  return Number.isNaN(date.getTime()) ? "" : date.toISOString();
}

// Explicit allowlist: never serialize a task object or include email or free text.
export function reportCsv(tasks, now = Date.now()) {
  const rows = [["ID", "Источник", "Результат", "Попытка", "Обновлено (UTC)"]];
  for (const task of tasks) {
    if (!isValidId(task?.id)) throw new Error("Не удалось проверить ID задачи");
    rows.push([
      task.id.trim(),
      sources[sourceOf(task)],
      results[classify(task, now)],
      Number.isSafeInteger(task.attempt) && task.attempt > 0 ? task.attempt : "",
      toUtc(task.updated_at),
    ]);
  }
  return "\uFEFF" + rows.map(row => row.map(csvCell).join(";")).join("\r\n") + "\r\n";
}

// Ask for one extra row to distinguish a full page from the end of the list.
// An insertion at the top between offset requests can repeat a task ID.
export async function loadWindow(limit, fetchPage) {
  const rows = new Map();
  let offset = 0;
  while (rows.size <= limit) {
    // Read more than one row at a page boundary so that a single duplicate
    // cannot hide the first new row on the following page.
    const size = Math.min(500, Math.max(50, limit + 1 - rows.size));
    const page = await fetchPage(size, offset);
    const previousSize = rows.size;
    for (const item of page) {
      if (!rows.has(item.id)) rows.set(item.id, item);
    }
    if (page.length < size) break;
    if (rows.size === previousSize) throw new Error("Повтор страницы при загрузке задач");
    offset += page.length;
  }
  return { items: Array.from(rows.values()).slice(0, limit), more: rows.size > limit };
}
