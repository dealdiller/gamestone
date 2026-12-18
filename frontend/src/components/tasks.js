import { useEffect, useState } from "react";
import axios from "axios";

export const api = axios.create({ timeout: 12000 });

export const labels = {
  NEW: "В очереди",
  PENDING_EMAIL_CREATION: "Создание почты",
  PENDING_STEAM_CREATION: "Создание аккаунта Steam",
  PENDING_2FA_BINDING: "Привязка 2FA",
  SIMULATED: "Симуляция завершена",
  IMPORTED: "Импортировано",
  READY: "Готово",
  FAILED_QUEUE: "Очередь недоступна",
  FAILED_EMAIL_CREATION: "Ошибка почты",
  FAILED_STEAM_CREATION: "Ошибка Steam",
  FAILED_2FA_BINDING: "Ошибка 2FA",
};

export function statusLabel(status, source) {
  // Before 0.3 the same status was used for simulations and imported results.
  if (status === "READY" && source === "simulation") return labels.SIMULATED;
  if (status === "READY" && source === "gamestone") return labels.IMPORTED;
  return labels[status];
}

export function group(status) {
  if (["READY", "SIMULATED", "IMPORTED"].includes(status)) return "ready";
  return status.startsWith("FAILED_") ? "failed" : "working";
}

const shortTime = new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit" });
const longTime = new Intl.DateTimeFormat("ru-RU", { timeStyle: "medium" });

export function time(value, seconds = false) {
  return (seconds ? longTime : shortTime).format(new Date(value));
}

// Only one in-flight request per resource. Abort it when the selected task changes.
export function usePolling(path, revision) {
  const [snapshot, setSnapshot] = useState(null);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    const { signal } = controller;
    let timer;
    async function refresh() {
      try {
        const { data } = await api.get(path, { signal });
        if (!signal.aborted) setSnapshot({ path, data, error: false });
      } catch {
        if (!signal.aborted) {
          setSnapshot(old => ({ path, data: old?.path === path ? old.data : null, error: true }));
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
  }, [path, revision]);
  return snapshot?.path === path ? snapshot : {};
}
