import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, CircleUserRound, LogOut, X } from "lucide-react";
import { api, time } from "./tasks";

const prefix = "/api/v1/steam";
const action = { headers: { "X-Gamestone-Action": "steam" } };
const messages = {
  "#steam-account": "Сеанс истёк. Войдите повторно.",
  "#steam-cancelled": "Вход отменён.",
  "#steam-invalid": "Ответ Steam не удалось подтвердить. Начните вход заново.",
  "#steam-unavailable": "Сервис временно недоступен. Попробуйте позже.",
};

function SteamDialog({ result, close }) {
  const dialog = useRef(null);
  const [session, setSession] = useState(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [revision, refresh] = useState(0);

  useEffect(() => {
    const node = dialog.current;
    node.showModal();
    return () => node.close();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let timer;
    async function readSession() {
      try {
        const { data } = await api.get(prefix + "/session", { signal });
        if (signal.aborted) return;
        setSession(data);
        if (data.steam_id) {
          const remaining = new Date(data.expires_at).getTime() - Date.now();
          timer = setTimeout(readSession, Math.max(2000, Math.min(60000, remaining)));
        }
      } catch {
        if (!signal.aborted) {
          setSession(null);
          setProblem("Не удалось проверить сеанс. Откройте панель по адресу 127.0.0.1:8000 или проверьте связь.");
        }
      }
    }
    readSession();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [revision]);

  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    setProblem("");
    if (!session) {
      refresh(value => value + 1);
      return;
    }
    setBusy(true);
    try {
      if (session.steam_id) {
        await api.post(prefix + "/logout", null, action);
        close();
      } else {
        const { data } = await api.post(prefix + "/login", null, action);
        const target = new URL(data.url);
        if (target.origin !== "https://steamcommunity.com" || target.pathname !== "/openid/login"
            || target.username || target.password) throw new Error("Unexpected provider");
        window.location.assign(target.href);
      }
    } catch {
      setBusy(false);
      setProblem(session.steam_id ? "Не удалось завершить сеанс. Повторите попытку." :
        "Не удалось начать вход. Проверьте связь с сервером.");
    }
  }

  const waiting = busy || (!session && !problem);
  return (
    <dialog ref={dialog} className="steam-dialog" aria-labelledby="steam-title" onCancel={e => {
      e.preventDefault();
      if (!busy) close();
    }} onClick={e => { if (e.target === dialog.current && !busy) close(); }}>
      <form onSubmit={submit}>
        <div className="dialog-heading">
          <h2 id="steam-title">{session?.steam_id ? "SteamID подтверждён" : "Аккаунт Steam"}</h2>
          <button type="button" className="close" disabled={busy} aria-label="Закрыть" onClick={close}><X /></button>
        </div>
        {session?.steam_id ? <>
          <dl>
            <div><dt>SteamID</dt><dd className="steam-id">{session.steam_id}</dd></div>
            <div><dt>Сеанс до</dt><dd>{time(session.expires_at, true)}</dd></div>
            <div><dt>Почта Outlook</dt><dd>Не проверена</dd></div>
            <div><dt>Steam Guard</dt><dd>Не проверен</dd></div>
          </dl>
          <p className="hint">Вход действует только в этом браузере. Учебные задачи не связаны с вашим профилем.</p>
        </> : session && <>
          <p>Войдите на сайте <strong>steamcommunity.com</strong>. После входа Gamestone покажет подтверждённый SteamID. Сеанс действует один час.</p>
          <p className="hint">Пароль и код восстановления в Gamestone вводить не нужно. Вход не подтверждает почту Outlook или подключение Steam Guard.</p>
          {messages[result] && <p role="status" className="steam-message">{messages[result]}</p>}
        </>}
        {session && <a href="https://help.steampowered.com/en/faqs/view/6891-E071-C9D9-0134"
          target="_blank" rel="noopener noreferrer">Как подключить Steam Guard <ArrowUpRight size={17} aria-hidden /></a>}
        {problem && <p role="alert" className="notice">{problem}</p>}
        <button type="submit" className="primary" disabled={waiting}>
          {waiting ? "Подождите…" : !session ? "Повторить проверку" :
            session.steam_id ? <><LogOut size={20} aria-hidden />Завершить сеанс</> :
            <>Войти через Steam <ArrowUpRight size={20} aria-hidden /></>}
        </button>
      </form>
    </dialog>
  );
}

export default function SteamAccount() {
  const [result, setResult] = useState(null);
  useEffect(() => {
    if (Object.hasOwn(messages, window.location.hash)) {
      setResult(window.location.hash);
      window.history.replaceState(window.history.state, "", window.location.pathname);
    }
  }, []);
  return <>
    <button className="steam-account" type="button" onClick={() => setResult("")} aria-label="Аккаунт Steam">
      <CircleUserRound size={20} aria-hidden />Steam
    </button>
    {result !== null && <SteamDialog result={result} close={() => setResult(null)} />}
  </>;
}
