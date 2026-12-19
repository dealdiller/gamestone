import { useState } from "react";
import { Check, CircleAlert, Copy, LoaderCircle, Minus, RefreshCw, X } from "lucide-react";
import { api, group, statusLabel, time, usePolling } from "./tasks";
import { needsAttention, sourceOf, sources } from "./state-report.mjs";

const dateTime = new Intl.DateTimeFormat("ru-RU", { dateStyle: "short", timeStyle: "short" });

function Event({ entry, next, source, guardStatus, review }) {
  const failure = group(entry.status) === "failed";
  const attention = !next && review;
  const active = !next && !attention && group(entry.status, source) === "working";
  const incomplete = next && next.attempt === entry.attempt && group(next.status) === "failed";
  const Icon = failure ? X : attention ? CircleAlert : active ? LoaderCircle : incomplete ? Minus : Check;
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
    <li className={failure ? "failed" : attention ? "review" : active ? "working" : incomplete ? "incomplete" : "ready"}>
      <span className="step"><Icon size={18} strokeWidth={2.6} aria-hidden /></span>
      <div>{name}</div>
      <time dateTime={entry.created_at}>{time(entry.created_at, true)}</time>
      {note && <small>{note}</small>}
    </li>
  );
}

function CaptchaPanel({ task, onUpdated }) {
  const [solution, setSolution] = useState("");
  const [pending, setPending] = useState(false);
  const [problem, setProblem] = useState("");
  const imageKey = "/api/v1/tasks/" + task.id + "/captcha-image";

  async function submit(event) {
    event.preventDefault();
    setPending(true);
    setProblem("");
    try {
      await api.post("/api/v1/tasks/" + task.id + "/captcha", { solution });
      setSolution("");
      onUpdated(task.id);
    } catch (err) {
      setProblem(err.response?.status === 409 ? "Задача уже обработана. Обновите карточку." :
        "Не удалось отправить решение. Попробуйте ещё раз.");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="captcha" role="group" aria-label="Капча Microsoft">
      <p className="hint">Введите символы с картинки капчи Microsoft. Задача продолжится после отправки.</p>
      <img src={imageKey} alt="Капча Microsoft" width={216} height={96} loading="lazy" />
      <form onSubmit={submit}>
        <input
          value={solution}
          onChange={e => setSolution(e.target.value)}
          autoComplete="off"
          spellCheck={false}
          placeholder="Символы капчи"
          aria-label="Символы капчи"
          maxLength={12}
          pattern="[A-Za-z0-9]{4,12}"
        />
        <button type="submit" className="retry" disabled={pending || solution.length < 4}>
          {pending ? "Отправляем…" : "Отправить капчу"}
        </button>
      </form>
      {problem && <p className="notice" role="alert">{problem}</p>}
    </div>
  );
}

function ActivityPanel({ steps }) {
  if (!steps.length) return null;
  return (
    <section className="activity" aria-label="Ход регистрации">
      <h3>Как это происходит</h3>
      <ol>
        {steps.map((step, i) => (
          <li key={i} className={step.status}>
            <span className="step">{step.status === "done" ? <Check size={18} /> :
              step.status === "waiting" ? <Minus size={18} /> : <LoaderCircle size={18} />}</span>
            <div>
              <div>{step.phase}</div>
              <small>{step.detail}</small>
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}

export default function TaskStatusCard({ task, revision, onUpdated, now }) {
  const { data, error } = usePolling("/api/v1/tasks/" + task.id + "/status", revision);
  const [copied, setCopied] = useState(false);
  const [pending, setPending] = useState(false);
  const [problem, setProblem] = useState("");
  const current = data && Date.parse(data.updated_at) >= Date.parse(task.updated_at) ? data : task;
  const status = current.status;
  const kind = group(status, task.source, current.updated_at, now);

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
        err.response?.status === 503 && typeof err.response.data?.detail === "string" ? err.response.data.detail :
        "Не удалось отправить задачу. Проверьте очередь.");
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
        <span role="status" className={"badge " + kind}>{statusLabel(status, task.source, current.updated_at, now)}</span>
      </div>
      <div className="record-info">
        <span>{sources[sourceOf(task)]}</span>
        <span>Попытка {current.attempt}</span>
        <span>Обновлено <time dateTime={current.updated_at}>{dateTime.format(new Date(current.updated_at))}</time></span>
      </div>
      {kind === "review" && <p className="review-note">
        {needsAttention(current, now)
          ? "Статус «" + statusLabel(status, task.source) + "» не менялся как минимум 5 минут."
          : "Результат требует проверки. Данных для подтверждения завершения недостаточно."}
      </p>}
      <h3>{task.source === "simulation" ? "История симуляции" : "История процесса"}</h3>
      <ActivityPanel steps={data?.activity ?? []} />
      {error && <p className="notice" role="alert">Не удалось обновить историю. Повторяем запрос.</p>}
      {!data && !error && <p className="hint">Загружаем историю…</p>}
      {status === "WAITING_CAPTCHA" && data?.captcha &&
        <CaptchaPanel task={task} onUpdated={onUpdated} />}
      <ol className="history">
        {data?.logs.map((entry, i) => (
          <Event key={i} review={kind === "review"} entry={entry} next={data.logs[i + 1]} source={data.source} guardStatus={data.guard_status} />
        ))}
      </ol>
      {problem && <p className="notice" role="alert">{problem}</p>}
      {data?.can_retry && kind === "failed" &&
        <button type="button" className="retry" disabled={pending} onClick={retry}>
          <RefreshCw size={22} aria-hidden />{pending ? "Отправляем…" : "Повторить задачу"}
        </button>}
    </section>
  );
}
