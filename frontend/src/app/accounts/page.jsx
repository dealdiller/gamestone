"use client";

import { useEffect, useState } from "react";
import axios from "axios";
import { ArrowLeft, Download, Search } from "lucide-react";

const api = axios.create({ timeout: 12000 });
const EXPORT_TOKEN = "2befb6431f07cf287e9f69c846b19e3320667e2fc9e379fbb0c028e87fab83d8";

export default function AccountsPage() {
  const [accounts, setAccounts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [problem, setProblem] = useState("");
  const [query, setQuery] = useState("");

  useEffect(() => {
    async function load() {
      try {
        const { data } = await api.get("/api/v1/export/ready", {
          headers: { "X-Gamestone-Key": EXPORT_TOKEN },
        });
        setAccounts(data.items || data);
        setProblem("");
      } catch (err) {
        setProblem(err.response?.status === 401 ? "Неверный ключ доступа." :
          "Не удалось загрузить аккаунты. Проверьте соединение.");
      } finally {
        setLoading(false);
      }
    }
    load();
  }, []);

  const filtered = accounts.filter(acc =>
    !query || acc.email.toLowerCase().includes(query.toLowerCase()) ||
    acc.steam_id?.includes(query)
  );

  function exportCsv() {
    const headers = ["ID", "Email", "Пароль", "Steam ID", "R-код 2FA", "ma_file_url"];
    const rows = filtered.map(acc => [
      acc.task_id,
      acc.email,
      acc.password,
      acc.steam_id || "",
      acc.steam_guard_r_code || "",
      acc.ma_file_url || "",
    ]);
    const csv = [headers, ...rows].map(row => row.map(cell => `"${cell}"`).join(",")).join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "gamestone-accounts.csv";
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return (
    <main>
      <div className="heading">
        <h1>Хранилище аккаунтов</h1>
        <button className="primary" onClick={() => window.location.href = "/"}>
          <ArrowLeft size={18} />
          К задачам
        </button>
      </div>

      <div className="search">
        <Search size={23} aria-hidden />
        <input
          placeholder="Поиск по email или Steam ID"
          aria-label="Поиск аккаунтов"
          type="search"
          value={query}
          onChange={e => setQuery(e.target.value)}
        />
      </div>

      {loading && <p className="hint">Загружаем аккаунты…</p>}
      {problem && <p className="notice" role="alert">{problem}</p>}
      {!loading && !problem && filtered.length === 0 && (
        <p className="hint">Нет аккаунтов для отображения.</p>
      )}

      {filtered.length > 0 && (
        <>
          <button className="primary" onClick={exportCsv}>
            <Download size={18} />
            Экспорт CSV
          </button>
          <div className="accounts-table">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Email</th>
                  <th>Пароль</th>
                  <th>Steam ID</th>
                  <th>R-код 2FA</th>
                  <th>ma_file</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map(acc => (
                  <tr key={acc.task_id}>
                    <td><code>{acc.task_id.slice(0, 8)}</code></td>
                    <td>{acc.email}</td>
                    <td><code>{acc.password}</code></td>
                    <td>{acc.steam_id || "—"}</td>
                    <td>{acc.steam_guard_r_code ? <code>{acc.steam_guard_r_code}</code> : "—"}</td>
                    <td>
                      {acc.ma_file_url ? (
                        <a href={acc.ma_file_url} target="_blank" rel="noopener">
                          Скачать
                        </a>
                      ) : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </main>
  );
}