import { useState } from "react";
import { Download } from "lucide-react";
import { reportCsv } from "./state-report.mjs";

export default function ReportButton({ rows, now, offline }) {
  const [error, setError] = useState("");
  const disabled = offline || !rows || rows.length === 0;

  function handleClick() {
    if (disabled) return;
    setError("");
    let url = null;
    let link = null;
    try {
      const csv = reportCsv(rows, now);
      const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
      url = URL.createObjectURL(blob);
      link = document.createElement("a");
      link.href = url;
      link.download = "gamestone-status.csv";
      document.body.appendChild(link);
      link.click();
    } catch {
      setError("Не удалось подготовить отчёт. Попробуйте ещё раз.");
    } finally {
      link?.remove();
      if (url) setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
  }

  return (
    <div className="report">
      <button
        type="button"
        className="report-button"
        disabled={disabled}
        onClick={handleClick}
        title="В файл попадут только показанные строки реестра, без данных доступа."
      >
        <Download size={16} aria-hidden="true" />
        Отчёт CSV
      </button>
      {error && <span role="status">{error}</span>}
    </div>
  );
}
