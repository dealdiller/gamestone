"use client";

import { useState } from "react";
import { ArrowLeft, Check, ChevronDown, ChevronRight, CircleAlert, FlaskConical, LoaderCircle, Plus, Search, X } from "lucide-react";
import { api, group, statusLabel, time, usePolling } from "../components/tasks";
import { filterRows, loadWindow, sources, results } from "../components/state-report.mjs";
import ReportButton from "../components/ReportButton";
import NewTaskDialog from "../components/NewTaskDialog";
import SteamAccount from "../components/SteamAccount";
import TaskStatusCard from "../components/TaskStatusCard";

const sourceFilters = { ...sources, live: "Внешние", gamestone: "Импорт", unknown: "Без источника" };
const resultFilters = { ...results, simulated: "Симуляция", imported: "Импорт" };
const icons = { ready: Check, working: LoaderCircle, failed: X, review: CircleAlert };

async function fetchTasks(limit, signal) {
  return loadWindow(limit, async (size, offset) => {
    const { data } = await api.get("/api/v1/tasks", { params: { limit: size, offset }, signal });
    return data;
  });
}

function Filter({ label, value, options, onChange }) {
  return (
    <div className="registry-filter">
      <select aria-label={label} value={value} onChange={e => onChange(e.target.value)}>
        <option value="all">{label}</option>
        {Object.entries(options).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
      </select>
      <ChevronDown aria-hidden size={17} />
    </div>
  );
}

function Header({ connected, loading }) {
  return (
    <header className="bar">
      <div className="brand">
        <svg width="36" height="36" viewBox="0 0 32 32" aria-hidden="true">
          <path fill="#32bc60" d="M1 12 9 3h14l8 9-15 17z"/>
          <path fill="#49d66b" d="M1 12 9 3h14l8 9z"/>
          <path fill="#76e780" d="M9 12 16 3l7 9z"/>
          <path fill="#57db6f" d="M9 12h14l-7 17z"/>
        </svg>
        Gamestone
      </div>
      <div className="environment"><FlaskConical size={24} strokeWidth={1.7} aria-hidden />Учебный стенд</div>
      <span className={"connection " + (loading ? "waiting" : connected ? "online" : "offline")}>
        {loading ? "Проверка…" : connected ? "На связи" : "Нет связи"}
      </span>
      <SteamAccount />
    </header>
  );
}

function TaskRow({ item, selected, onClick, now }) {
  const kind = group(item.status, item.source, item.updated_at, now);
  const Icon = icons[kind];
  return (
    <li>
      <button type="button" className="task" aria-current={selected ? "true" : undefined} onClick={onClick}>
        <span className={"symbol " + kind}><Icon size={23} strokeWidth={2.6} aria-hidden /></span>
        <span className="summary">
          <strong title={item.email}>{item.email}</strong>
          <span>{statusLabel(item.status, item.source, item.updated_at, now)}</span>
        </span>
        <time dateTime={item.created_at}>{time(item.created_at)}</time>
        <ChevronRight className="chevron" aria-hidden />
      </button>
    </li>
  );
}

export default function Page() {
  const [selectedId, selectTask] = useState(null);
  const [showDetails, setShowDetails] = useState(false);
  const [newTask, setNewTask] = useState(false);
  const [source, setSource] = useState("all");
  const [result, setResult] = useState("all");
  const [query, setQuery] = useState("");
  const [revision, reload] = useState(0);
  const [limit, setLimit] = useState(50);

  const tasks = usePolling(limit, revision, fetchTasks);
  const health = usePolling("/healthz", revision);
  const now = tasks.receivedAt;
  const rows = tasks.data?.items ?? [];
  const filtered = Boolean(query.trim()) || result !== "all" || source !== "all";
  const items = filterRows(rows, { query, source, result }, now);
  const selected = items.find(item => item.id === selectedId) ?? items[0];
  const loading = !tasks.data && !tasks.error;
  const offline = tasks.error || health.error;

  function open(id) {
    selectTask(id);
    setShowDetails(true);
  }

  function resetFilters() {
    setQuery("");
    setSource("all");
    setResult("all");
    selectTask(null);
  }

  function updated(id) {
    setNewTask(false);
    resetFilters();
    open(id);
    reload(v => v + 1);
    document.querySelector(".scroll-list")?.scrollTo({ top: 0 });
  }

  return (
    <>
      <Header connected={!offline} loading={loading} />
      <main className={showDetails && selected ? "show-details" : ""}>
        <div className="heading">
          <h1>Задачи</h1>
          <button className="primary" type="button" onClick={() => setNewTask(true)}>
            <Plus size={26} aria-hidden />Новая задача
          </button>
          <button className="primary" type="button" onClick={() => window.location.href = "/accounts"}>
            Хранилище аккаунтов
          </button>
        </div>
        <button type="button" className="back" onClick={() => setShowDetails(false)}>
          <ArrowLeft size={21} aria-hidden />Все задачи
        </button>
        {offline && <p className="notice" role="alert">Связь со стендом прервана. Повторяем запрос каждые 5 секунд.</p>}
        <div className="workspace">
          <section className="queue" aria-label="Список задач">
            <div className="search">
              <Search size={23} aria-hidden />
              <input placeholder="Поиск по почте или ID" aria-label="Поиск по почте или ID" type="search"
                value={query} onChange={e => { setQuery(e.target.value); selectTask(null); }} />
            </div>
            <div className="registry-filters">
              <Filter label="Все источники" options={sourceFilters} value={source} onChange={setSource} />
              <Filter label="Все статусы" options={resultFilters} value={result} onChange={setResult} />
            </div>
            <div className="registry-summary">
              <span aria-live="polite">{loading ? "Загрузка…" :
                `Показано ${items.length} из ${rows.length}${tasks.data?.more ? "+" : ""}`}</span>
              <ReportButton rows={items} now={now} offline={offline} />
            </div>
            <div className="scroll-list">
              <ul>
                {items.map(item => <TaskRow key={item.id} item={item} now={now}
                  selected={selected.id === item.id} onClick={() => open(item.id)} />)}
              </ul>
              {!items.length && <p className="empty">{loading ? "Загружаем задачи…" :
                tasks.error ? "Не удалось загрузить задачи" :
                filtered ? "Нет подходящих задач" : "Пока нет задач"}</p>}
              {!items.length && filtered && !loading && !tasks.error &&
                <button className="load reset-small" onClick={resetFilters}>Сбросить фильтры</button>}
              {tasks.data?.more &&
                <button className="load" onClick={() => setLimit(count => count + 50)}>Показать ещё</button>}
            </div>
          </section>
          {selected ? <TaskStatusCard now={now} key={selected.id} task={selected} revision={revision} onUpdated={updated} />
            : <section className="details placeholder">
                {!loading && !tasks.error && (filtered ?
                  <button className="retry" onClick={resetFilters}>Сбросить фильтры</button> :
                  <p>Создайте задачу, чтобы увидеть историю процесса.</p>)}
              </section>}
        </div>
      </main>
      {newTask && <NewTaskDialog onCreated={updated} onClose={() => setNewTask(false)} />}
    </>
  );
}
