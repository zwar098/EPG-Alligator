import { ChangeEvent, useEffect, useRef, useState } from "react";
import { AlertsInfo, api, Settings } from "../api";
import { ErrorNote, Field, timeAgo, useAction, useApi } from "./ui";

const APPRISE_DOCS = "https://github.com/caronc/apprise/wiki";

/** Apprise URLs (write-only, like the API key), when to alert, and a test button. `s`: as edited; the
 *  page saves it. `settings`: as saved. */
export default function NotificationSettings({ s, set, settings, onSaved }: {
  s: Settings;
  set: (p: Partial<Settings>) => void;
  settings: Settings;
  onSaved: (s: Settings) => void;
}) {
  const info = useApi<AlertsInfo>("/api/alerts");
  const urls = typeof s.notify_urls === "string" ? s.notify_urls : "";
  // Saved, here or by another section: the list of services may be new.
  const known = useRef(settings);
  useEffect(() => {
    if (known.current !== settings) info.reload();
    known.current = settings;
  }, [settings]);
  // An emptied box isn't 0, which would turn reminders off.
  const hours = (key: "alert_down_hours" | "alert_guide_left_hours" | "alert_reminder_hours") => ({
    value: Number.isNaN(s[key]) ? "" : s[key],
    onChange: (e: ChangeEvent<HTMLInputElement>) => set({ [key]: e.target.value === "" ? NaN : Number(e.target.value) }),
  });
  const [note, setNote] = useState<string | null>(null);
  const action = useAction();

  const flash = (text: string) => {
    setNote(text);
    window.setTimeout(() => setNote(null), 4000);
  };
  const test = () =>
    action.run(async () => {
      const r = await api.post<{ services: string[] }>("/api/alerts/test", { notify_urls: urls.trim() || null });
      flash(`Test sent to ${r.services.join(", ") || "your service"}`);
      info.reload();
    });
  const remove = () =>
    action.run(async () => {
      await api.del("/api/alerts/urls");
      onSaved({ ...settings, has_notify_urls: false });
      info.reload();
      flash("Removed. No alerts will be sent.");
    });

  const saved = info.data;
  const last = saved?.last;
  return (
    <div className="stack">
      <p className="muted small" style={{ margin: 0 }}>
        Get told when a source stops downloading, before the guide runs out. Alerts go through{" "}
        <a href={APPRISE_DOCS} target="_blank" rel="noreferrer">Apprise</a>, so Discord, Telegram, ntfy, Pushover, Gotify, email
        and many more work.
      </p>
      <Field
        label="Notification URLs"
        hint={
          settings.has_notify_urls && saved
            ? <>Saved: {saved.urls} URL{saved.urls === 1 ? "" : "s"}{saved.services.length ? ` (${saved.services.join(", ")})` : ""}. Enter new ones to replace them. They're never shown again, as they contain tokens.</>
            : <>One per line, e.g. <code>discord://webhook_id/webhook_token</code> or <code>ntfy://ntfy.sh/your-topic</code>.</>
        }
      >
        <textarea rows={2} value={urls} onChange={(e) => set({ notify_urls: e.target.value })} spellCheck={false} autoComplete="off"
                  placeholder={settings.has_notify_urls ? "•••••••• (saved)" : "discord://webhook_id/webhook_token"} />
      </Field>
      <div className="grid-3">
        <Field label="Alert after a source is down for" hint="Hours. Failed downloads are retried after 15 min, 30 min, 1 h…">
          <input type="number" min={0.25} step={0.25} {...hours("alert_down_hours")} />
        </Field>
        <Field label="Alert when guide data left is under" hint="Hours, for the channels that rely on that source alone.">
          <input type="number" min={1} step={1} {...hours("alert_guide_left_hours")} />
        </Field>
        <Field label="Remind every" hint="Hours, until it works again or you acknowledge it. 0 = no reminders.">
          <input type="number" min={0} step={1} {...hours("alert_reminder_hours")} />
        </Field>
      </div>
      {last && (
        <div className={`small ${last.ok ? "muted" : "error-text"}`}>
          {last.ok ? "Last alert sent" : "Last alert failed"} {timeAgo(last.at)}: {last.message}
        </div>
      )}
      <ErrorNote error={action.error} />
      <div className="row gap wrap">
        {settings.has_notify_urls && (
          <button className="btn" disabled={action.busy} onClick={remove}>Remove URLs</button>
        )}
        <button className="btn" disabled={action.busy || !(urls.trim() || settings.has_notify_urls)} onClick={test}>
          Send test
        </button>
        {note && <span className="muted small">{note}</span>}
      </div>
    </div>
  );
}
