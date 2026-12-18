import { useState } from "react";
import { Check, Copy, LoaderCircle, Minus, RefreshCw, X } from "lucide-react";
import { api, group, statusLabel, time, usePolling } from "./tasks";

function Event({ entry, next, source, guardStatus }) {
  const failure = group(entry.status) === "failed";
  const active = !next && group(entry.status) === "working";
  const incomplete = next && next.attempt === entry.attempt && group(next.status) === "failed";
  const Icon = failure ? X : active ? LoaderCircle : incomplete ? Minus : Check;
  const name = entry.status !== "NEW" ? statusLabel(entry.status, source) :
    entry.attempt > 1 ? "Повторная попытка №" + entry.attempt : "Задача создана";
  const notes = {
    simulation: next ? "Тестовый сбой первой попытки." : "Тестовый сбой. Повторите задачу.",
    broker: "Не удалось отправить задачу в очередь.",
    imported: "Тестовый импорт из Gamestone. Привязка Steam Guard не проверялась.",
    invalid_data: "Не удалось проверить данные задачи.",
    service_error: next ? "Сбой учебного сервиса." : "Сбой учебного сервиса. Повторите задачу.",
    unconfirmed: "Подтверждение привязки не получено.",
  };
  const note = notes[entry.reason] ?? (["READY", "SIMULATED"].includes(entry.status) && guardStatus === "SIMULATED" ?
    "Аккаунты не создавались. Steam Guard не подключался." : null);
  return (
    <li className={failure ? "failed" : active ? "working" : incomplete ? "incomplete" : "ready"}>
      <span className="step"><Icon size={18} strokeWidth={2.6} aria-hidden /></span>
      <div>{name}</div>
      <time dateTime={entry.created_at}>{time(entry.created_at, true)}</time>
      {note && <small>{note}</small>}
    </li>
  );
}

export default function TaskStatusCard({ task, revision, onUpdated }) {
  const { data, error } = usePolling("/api/v1/tasks/" + task.id + "/status", revision);
  const [copied, setCopied] = useState(false);
  const [pending, setPending] = useState(false);
  const [problem, setProblem] = useState("");
  const status = data && data.updated_at >= task.updated_at ? data.status : task.status;

  async function copyId() {
    try {
      await navigator.clipboard.writeText(task.id);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setProblem("ID для копирования — " + task.id);
    }
  }

  async function retry() {
    setPending(true);
    setProblem("");
    try {
      await api.post("/api/v1/tasks/" + task.id + "/retry");
      onUpdated(task.id);
    } catch (err) {
      setProblem(err.response?.status === 409 ? "Эта задача уже запущена или завершена." :
        "Не удалось отправить задачу. Проверьте очередь.");
      onUpdated(task.id);
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="details" aria-label="Карточка задачи">
      <div className="identity">
        <h2>{task.email}</h2>
        <div className="identifier">
          <span title={task.id}>ID {task.id.slice(0, 8)}</span>
          <button type="button" className="copy" aria-label="Скопировать ID" onClick={copyId}>
            {copied ? <Check size={19} /> : <Copy size={19} />}
          </button>
          {copied && <span className="sr-only" role="status">ID скопирован</span>}
        </div>
        <span role="status" className={"badge " + group(status)}>{statusLabel(status, task.source)}</span>
      </div>
      <h3>{task.source === "simulation" ? "История симуляции" : "История процесса"}</h3>
      {error && <p className="notice" role="alert">Не удалось обновить историю. Повторяем запрос.</p>}
      {!data && !error && <p className="hint">Загружаем историю…</p>}
      <ol className="history">
        {data?.logs.map((entry, i) => (
          <Event key={i} entry={entry} next={data.logs[i + 1]} source={data.source} guardStatus={data.guard_status} />
        ))}
      </ol>
      {problem && <p className="notice" role="alert">{problem}</p>}
      {data?.can_retry && group(status) === "failed" &&
        <button type="button" className="retry" disabled={pending} onClick={retry}>
          <RefreshCw size={22} aria-hidden />{pending ? "Отправляем…" : "Повторить задачу"}
        </button>}
    </section>
  );
}
