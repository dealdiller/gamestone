import { useEffect, useState } from "react";
import axios from "axios";
import { classify, needsAttention, results } from "./state-report.mjs";

export const api = axios.create({ timeout: 12000 });

export const labels = {
  NEW: "В очереди",
  PENDING_EMAIL_CREATION: "Создание почты",
  PENDING_STEAM_CREATION: "Создание аккаунта Steam",
  PENDING_2FA_BINDING: "Привязка 2FA",
  WAITING_CAPTCHA: "Ждёт капчу",
  LIVE: "Завершено (внешняя)",
  SIMULATED: "Симуляция завершена",
  IMPORTED: "Импортировано",
  READY: "Готово",
  FAILED_QUEUE: "Очередь недоступна",
  FAILED_EMAIL_CREATION: "Ошибка почты",
  FAILED_STEAM_CREATION: "Ошибка Steam",
  FAILED_2FA_BINDING: "Ошибка 2FA",
};

export function statusLabel(status, source, updated_at, now) {
  const task = { status, source, updated_at };
  const kind = classify(task, now);
  if (kind === "review") return needsAttention(task, now) ? "Нет обновлений" : "Нужна проверка";
  if (kind === "simulated" || kind === "imported") return results[kind];
  return labels[status] ?? results[kind];
}

export function group(status, source, updated_at, now) {
  const kind = classify({ status, source, updated_at }, now);
  return kind === "simulated" || kind === "imported" ? "ready" : kind;
}

const shortTime = new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit" });
const longTime = new Intl.DateTimeFormat("ru-RU", { timeStyle: "medium" });

export function time(value, seconds = false) {
  return (seconds ? longTime : shortTime).format(new Date(value));
}

async function fetchOne(path, signal) {
  const { data } = await api.get(path, { signal });
  return data;
}

// Only one in-flight request per resource. Abort it when the selected task changes.
export function usePolling(path, revision, load = fetchOne) {
  const [snapshot, setSnapshot] = useState(null);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    const { signal } = controller;
    let timer;
    async function refresh() {
      try {
        const data = await load(path, signal);
        if (!signal.aborted) setSnapshot({ path, data, error: false, receivedAt: Date.now() });
      } catch {
        if (!signal.aborted) {
          setSnapshot(old => old?.path === path ? { ...old, error: true } : { path, error: true });
        }
      } finally {
        if (!signal.aborted) timer = setTimeout(refresh, 5000);
      }
    }
    refresh();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [path, revision, load]);
  return snapshot?.path === path ? snapshot : {};
}
