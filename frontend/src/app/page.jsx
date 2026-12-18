"use client";

import { useState } from "react";
import { ArrowLeft, Check, ChevronRight, FlaskConical, LoaderCircle, Plus, Search, X } from "lucide-react";
import { group, statusLabel, time, usePolling } from "../components/tasks";
import NewTaskDialog from "../components/NewTaskDialog";
import SteamAccount from "../components/SteamAccount";
import TaskStatusCard from "../components/TaskStatusCard";

const tabs = { all: "Все", working: "В работе", ready: "Готовые", failed: "Ошибки" };
const icons = { ready: Check, working: LoaderCircle, failed: X };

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

function TaskRow({ item, selected, onClick }) {
  const kind = group(item.status);
  const Icon = icons[kind];
  return (
    <li>
      <button type="button" className="task" aria-current={selected ? "true" : undefined} onClick={onClick}>
        <span className={"symbol " + kind}><Icon size={23} strokeWidth={2.6} aria-hidden /></span>
        <span className="summary">
          <strong title={item.email}>{item.email}</strong>
          <span>{statusLabel(item.status, item.source)}</span>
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
  const [tab, setTab] = useState("all");
  const [query, setQuery] = useState("");
  const [revision, reload] = useState(0);
  const [limit, setLimit] = useState(50);

  const tasks = usePolling("/api/v1/tasks?limit=" + limit, revision);
  const health = usePolling("/healthz", revision);
  const text = query.trim().toLowerCase();
  const items = (tasks.data ?? []).filter(item =>
    (tab === "all" || group(item.status) === tab) &&
    (item.email.includes(text) || item.id.includes(text))
  );
  const selected = items.find(item => item.id === selectedId) ?? items[0];
  const loading = !tasks.data && !tasks.error;
  const offline = tasks.error || health.error;

  function open(id) {
    selectTask(id);
    setShowDetails(true);
  }

  function updated(id) {
    setNewTask(false);
    setQuery("");
    setTab("all");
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
            <div className="tabs" role="group" aria-label="Фильтр задач">
              {Object.entries(tabs).map(([key, label]) => (
                <button type="button" key={key} aria-pressed={tab === key} onClick={() => {
                  setTab(key);
                  selectTask(null);
                  setShowDetails(false);
                }}>{label}</button>
              ))}
            </div>
            <div className="scroll-list">
              <ul>
                {items.map(item => <TaskRow key={item.id} item={item}
                  selected={selected.id === item.id} onClick={() => open(item.id)} />)}
              </ul>
              {!items.length && <p className="empty">{loading ? "Загружаем задачи…" :
                tasks.error ? "Не удалось загрузить задачи" :
                query || tab !== "all" ? "Нет подходящих задач" : "Пока нет задач"}</p>}
              {tasks.data?.length === limit && limit < 500 &&
                <button className="load" onClick={() => setLimit(count => count + 50)}>Показать ещё</button>}
            </div>
          </section>
          {selected ? <TaskStatusCard key={selected.id} task={selected} revision={revision} onUpdated={updated} />
            : <section className="details placeholder">
                {!loading && !tasks.error && (query || tab !== "all" ?
                  <button className="retry" onClick={() => { setTab("all"); setQuery(""); }}>Сбросить фильтры</button> :
                  <p>Создайте задачу, чтобы увидеть историю процесса.</p>)}
              </section>}
        </div>
      </main>
      {newTask && <NewTaskDialog onCreated={updated} onClose={() => setNewTask(false)} />}
    </>
  );
}
