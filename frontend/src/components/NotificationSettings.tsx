import { useState } from "react";
import { AlertsInfo, api, Settings } from "../api";
import { ErrorNote, Field, timeAgo, useAction, useApi, useUnsaved } from "./ui";

const APPRISE_DOCS = "https://github.com/caronc/apprise/wiki";

/** Apprise URLs (write-only, like the API key), when to alert, and a test button. */
export default function NotificationSettings({ settings, onSaved }: { settings: Settings; onSaved: (s: Settings) => void }) {
  const info = useApi<AlertsInfo>("/api/alerts");
  const [urls, setUrls] = useState("");
  const [down, setDown] = useState(String(settings.alert_down_hours));
  const [guide, setGuide] = useState(String(settings.alert_guide_left_hours));
  const [remind, setRemind] = useState(String(settings.alert_reminder_hours));
  const [note, setNote] = useState<string | null>(null);
  const action = useAction();

  const flash = (text: string) => {
    setNote(text);
    window.setTimeout(() => setNote(null), 4000);
  };
  const dirty = urls.trim() !== "" || down !== String(settings.alert_down_hours) ||
    guide !== String(settings.alert_guide_left_hours) || remind !== String(settings.alert_reminder_hours);

  useUnsaved("notifications", dirty);

  const save = () =>
    action.run(async () => {
      const body: Record<string, unknown> = {
        alert_down_hours: Number(down), alert_guide_left_hours: Number(guide), alert_reminder_hours: Number(remind),
      };
      if (urls.trim()) body.notify_urls = urls;
      onSaved(await api.put<Settings>("/api/settings", body));
      setUrls("");
      info.reload();
      flash("Saved");
    });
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
        <textarea rows={2} value={urls} onChange={(e) => setUrls(e.target.value)} spellCheck={false} autoComplete="off"
                  placeholder={settings.has_notify_urls ? "•••••••• (saved)" : "discord://webhook_id/webhook_token"} />
      </Field>
      <div className="grid-3">
        <Field label="Alert after a source is down for" hint="Hours. Failed downloads are retried after 15 min, 30 min, 1 h…">
          <input type="number" min={0.25} step={0.25} value={down} onChange={(e) => setDown(e.target.value)} />
        </Field>
        <Field label="Alert when guide data left is under" hint="Hours, for the channels that rely on that source alone.">
          <input type="number" min={1} step={1} value={guide} onChange={(e) => setGuide(e.target.value)} />
        </Field>
        <Field label="Remind every" hint="Hours, until it works again or you acknowledge it. 0 = no reminders.">
          <input type="number" min={0} step={1} value={remind} onChange={(e) => setRemind(e.target.value)} />
        </Field>
      </div>
      {last && (
        <div className={`small ${last.ok ? "muted" : "error-text"}`}>
          {last.ok ? "Last alert sent" : "Last alert failed"} {timeAgo(last.at)}: {last.message}
        </div>
      )}
      <ErrorNote error={action.error} />
      <div className="row gap end">
        {note && <span className="muted small">{note}</span>}
        {settings.has_notify_urls && (
          <button className="btn" disabled={action.busy} onClick={remove}>Remove URLs</button>
        )}
        <button className="btn" disabled={action.busy || !(urls.trim() || settings.has_notify_urls)} onClick={test}>
          Send test
        </button>
        <button className="btn primary" disabled={action.busy || !dirty} onClick={save}>Save</button>
      </div>
    </div>
  );
}
