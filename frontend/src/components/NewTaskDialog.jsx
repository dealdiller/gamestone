import { useEffect, useRef, useState } from "react";
import { ChevronDown, X } from "lucide-react";
import { api } from "./tasks";

function Address({ name, required = false, domain = "@example.test" }) {
  return (
    <label>
      <span>{required ? "Имя ящика" : "Резервный ящик"} {!required && <small>(необязательно)</small>}</span>
      <div className="address">
        <input name={name} placeholder={required ? "atlas" : "reserve"} autoComplete="off"
          autoCapitalize="off" spellCheck={false} maxLength={63} required={required}
          title="Латинские буквы, цифры, точка, дефис или подчёркивание"
          pattern="[A-Za-z0-9][A-Za-z0-9._\-]*" />
        <span>{domain}</span>
      </div>
    </label>
  );
}

export default function NewTaskDialog({ onClose, onCreated }) {
  const dialog = useRef(null);
  const [pending, setPending] = useState(false);
  const [problem, setProblem] = useState("");
  const [mode, setMode] = useState("demo");
  useEffect(() => {
    const node = dialog.current;
    node.showModal();
    return () => node.close();
  }, []);

  async function submit(event) {
    event.preventDefault();
    if (pending) return;
    const fields = new FormData(event.currentTarget);
    const mode = fields.get("mode") || "demo";
    const address = key => fields.get(key) ? fields.get(key).toLowerCase() + (mode === "live" ? "@outlook.com" : "@example.test") : null;
    const email = address("email");
    const backup = address("backup");
    const count = Number(fields.get("count") || 1);
    if (backup === email) {
      setProblem("Укажите разные имена ящиков.");
      return;
    }
    setPending(true);
    setProblem("");
    try {
      const { data } = await api.post("/api/v1/tasks/new", {
        email, backup_email: backup, count, simulate_failure: fields.get("scenario") || null,
        mode,
      });
      onCreated(data.task_id);
    } catch (err) {
      const saved = err.response?.data?.detail?.task_id;
      if (saved) onCreated(saved);
      else setProblem(err.response?.status === 422 ? "Проверьте имена ящиков." :
        err.response?.status === 503 ? "Внешний режим отключён. Используйте демо." :
        "Не удалось подтвердить создание задачи. Проверьте список перед повтором.");
    } finally {
      setPending(false);
    }
  }

  return (
    <dialog ref={dialog} aria-labelledby="dialog-title" onCancel={e => {
      e.preventDefault();
      if (!pending) onClose();
    }} onClick={e => { if (e.target === dialog.current && !pending) onClose(); }}>
      <form onSubmit={submit}>
        <div className="dialog-heading">
          <h2 id="dialog-title">Новая задача</h2>
          <button type="button" className="close" disabled={pending} aria-label="Закрыть" onClick={onClose}><X /></button>
        </div>
        <p className="hint">Демо — учебный запуск без создания реальных аккаунтов. Внешняя задача — реальная регистрация Microsoft → Steam → Steam Guard.</p>
        <label>
          Режим
          <div className="scenario">
            <select name="mode" value={mode} onChange={e => setMode(e.target.value)} defaultValue="demo">
              <option value="demo">Демо (симуляция)</option>
              <option value="live">Внешняя задача (реальная регистрация)</option>
            </select>
            <ChevronDown size={20} aria-hidden />
          </div>
        </label>
        <Address name="email" required domain={mode === "live" ? "@outlook.com" : "@example.test"} />
        <Address name="backup" domain={mode === "live" ? "@outlook.com" : "@example.test"} />
        <label>
          Количество задач
          <input name="count" type="number" min="1" max="50" defaultValue="1" required />
        </label>
        <label>
          Сценарий
          <div className="scenario">
            <select name="scenario">
              <option value="">Успешный запуск</option>
              <option value="email">Ошибка почты при первой попытке</option>
              <option value="steam">Ошибка Steam при первой попытке</option>
              <option value="2fa">Ошибка 2FA при первой попытке</option>
            </select>
            <ChevronDown size={20} aria-hidden />
          </div>
        </label>
        {problem && <p role="alert" className="notice">{problem}</p>}
        <button className="primary" disabled={pending}>{pending ? "Создаём…" : "Создать задачу"}</button>
      </form>
    </dialog>
  );
}
