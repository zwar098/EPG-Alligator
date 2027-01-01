import { api } from "../api";
import { useAction } from "./ui";

export function span(seconds: number): string {
  const m = Math.max(1, Math.round(seconds / 60));
  if (m < 60) return `${m} min`;
  const h = Math.round(m / 60);
  return h < 48 ? `${h} h` : `${Math.round(h / 24)} days`;
}

/** "Down for 5 h · trying again in 12 min · Acknowledge" for a source whose downloads are failing. */
export default function Outage({ source, onChanged, retry = true }: {
  source: { id: number; failing_since: number | null; retry_at: number | null; acknowledged: boolean };
  onChanged: () => void;
  retry?: boolean; // false where the next try is shown elsewhere
}) {
  const action = useAction();
  if (!source.failing_since) return null;
  const now = Date.now() / 1000;
  const acknowledge = () =>
    action.run(async () => {
      await api.post(`/api/sources/${source.id}/alert/acknowledge`);
      onChanged();
    });
  return (
    <div className="small error-text">
      Down for {span(now - source.failing_since)}
      {retry && source.retry_at && source.retry_at > now && <> · trying again in {span(source.retry_at - now)}</>}
      {" · "}
      {source.acknowledged ? (
        <span className="muted">acknowledged, no reminders until it works again</span>
      ) : (
        <button className="link-btn" disabled={action.busy} onClick={acknowledge} title="Stop alert reminders for this outage">
          Acknowledge
        </button>
      )}
      {action.error && <span className="muted"> ({action.error})</span>}
    </div>
  );
}
