// "Fix this listing": an exception for one show, made from one of its listings in the Guide.
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Fix, FixOptions, RuleTrial, api } from "../api";
import { Tried } from "./Tried";
import { ErrorNote, Modal, plural, useAction, useApi } from "./ui";

// A name on its way to one of the Rules page's lists, which takes it once it opens.
let listLine: { list: string; name: string } | null = null;
export function takeListLine() {
  const line = listLine;
  listLine = null;
  return line;
}

/** A fix in words: "1st Look · every channel · always Series". */
export function FixWords({ fix, rules, types }: { fix: Fix; rules: Record<string, string>; types: Record<string, string> }) {
  return (
    <span>
      <strong>{fix.title}</strong>
      {fix.teams && <>: {fix.teams.join(" vs. ")}</>}
      <span className="muted"> · {fix.channel ? fix.channel.name : "every channel"} · </span>
      {fix.type ? `always ${types[fix.type] ?? fix.type}` : `without “${rules[fix.skip!] ?? fix.skip}”`}
    </span>
  );
}

const NOW_AS: Record<string, string> = { sports_game_replays: "sports", sports_event_replays: "sports_events" };
const SPORT = ["sports", "sports_events"];

export function FixListing({ id, rule, onBack, onClose }: { id: number; rule?: string; onBack: () => void; onClose: () => void }) {
  const { data: d, error } = useApi<FixOptions>(`/api/rules/fix/${id}`);
  return (
    <Modal title={d ? `Fix ${d.title}` : "Fix this listing"} onClose={onClose} wide>
      <ErrorNote error={error} />
      {!d && !error && <p className="muted">Loading…</p>}
      {d && <Choices d={d} rule={rule} onBack={onBack} onClose={onClose} />}
    </Modal>
  );
}

function Choices({ d, rule, onBack, onClose }: { d: FixOptions; rule?: string; onBack: () => void; onClose: () => void }) {
  const go = useNavigate();
  const [what, setWhat] = useState<"type" | "skip" | "name">(rule ? "skip" : "type");
  const [type, setType] = useState("");
  const [skip, setSkip] = useState(rule ?? (d.rules.length === 1 ? d.rules[0].id : ""));
  const [teams, setTeams] = useState(!!d.teams); // for a game, just that matchup unless asked
  const [here, setHere] = useState(false);
  const action = useAction();
  const [tried, setTried] = useState<{ result: RuleTrial; fix: string } | null>(null);
  const [busy, setBusy] = useState<"try" | "save" | null>(null);
  const [saved, setSaved] = useState(false);

  const fix: Fix = {
    title: d.title, teams: teams ? d.teams : null, channel: here ? d.channel : null,
    ...(what === "type" ? { type } : { skip }),
  };
  const ready = what === "type" ? !!type : what === "skip" && !!skip;
  const count = (t: boolean, c: boolean) => plural(d.counts.find((x) => x.teams === t && x.channel === c)?.count ?? 0, "listing");
  const run = (kind: "try" | "save") =>
    action.run(async () => {
      setBusy(kind);
      try {
        if (kind === "try") setTried({ result: await api.post<RuleTrial>("/api/rules/try", { add_fix: fix }), fix: JSON.stringify(fix) });
        else {
          await api.put("/api/rules", { add_fix: fix });
          setSaved(true);
        }
      } finally {
        setBusy(null);
      }
    });
  const rename = (list: string, name: string) => {
    listLine = { list, name };
    onClose();
    go("/rules#read_game");
  };
  const types = Object.fromEntries(d.types.map((t) => [t.id, t.name]));
  const rules = Object.fromEntries(d.rules.map((r) => [r.id, r.name]));

  if (saved)
    return (
      <div className="stack">
        <p>Saved: <FixWords fix={fix} rules={rules} types={types} />. The guide is rebuilding with it.</p>
        <p className="muted small">It's under <Link to="/rules#fixes" onClick={onClose}>Your fixes</Link> on the Rules page, where you can remove it.</p>
        <div className="row gap"><button className="btn primary" onClick={onClose}>Done</button></div>
      </div>
    );
  return (
    <div className="stack">
      {d.fixes.length > 0 && (
        <p className="note small">
          Already fixed: {d.fixes.map((f) => (f.type ? `always ${types[f.type] ?? f.type}` : "a rule isn't used on it")).join(", ")}. See{" "}
          <Link to="/rules#fixes" onClick={onClose}>Your fixes</Link>.
        </p>
      )}
      <fieldset className="fix-choice" disabled={!!busy}>
        <legend>What to fix</legend>
        <label>
          <input type="radio" name="fix-what" checked={what === "type"} onChange={() => setWhat("type")} />
          <span>
            Always sort this show as{" "}
            <select value={type} aria-label="Content type" onChange={(e) => { setWhat("type"); setType(e.target.value); }}>
              <option value="" disabled>Choose a type</option>
              {d.types.map((t) => (
                <option key={t.id} value={t.id}>{t.name}{t.id === (NOW_AS[d.type ?? ""] ?? d.type) ? " (now)" : ""}</option>
              ))}
            </select>
          </span>
        </label>
        {what === "type" && SPORT.includes(type) && <span className="field-hint">Whether an airing is a replay or a classic is still worked out.</span>}
        <label>
          <input type="radio" name="fix-what" checked={what === "skip"} disabled={!d.rules.length} onChange={() => setWhat("skip")} />
          <span>
            Don't use a rule on this show{" "}
            {d.rules.length > 0 && (
              <select value={skip} aria-label="Rule" onChange={(e) => { setWhat("skip"); setSkip(e.target.value); }}>
                <option value="" disabled>Choose a rule</option>
                {d.rules.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
              </select>
            )}
          </span>
        </label>
        {!d.rules.length && <span className="field-hint">No rule that can be skipped was used on this listing.</span>}
        <label>
          <input type="radio" name="fix-what" checked={what === "name"} disabled={!d.names.league && !d.names.teams.length} onChange={() => setWhat("name")} />
          <span>
            Rename a team or league
          </span>
        </label>
        {!d.names.league && !d.names.teams.length && <span className="field-hint">This listing names none.</span>}
        {what === "name" && (
          <div className="fix-names stack-sm">
            <span className="field-hint">Names are lists on the Rules page. Pick one, then type your name for it there.</span>
            <div className="row gap wrap">
              {d.names.league && <button className="btn small" onClick={() => rename("league_names", d.names.league!)}>{d.names.league}</button>}
              {d.names.teams.map((t) => <button key={t} className="btn small" onClick={() => rename("own_team_names", t)}>{t}</button>)}
            </div>
          </div>
        )}
      </fieldset>
      {what !== "name" && (
        <fieldset className="fix-choice" disabled={!!busy}>
          <legend>Applies to</legend>
          {d.teams && (
            <>
              <label>
                <input type="radio" name="fix-teams" checked={teams} onChange={() => setTeams(true)} />
                <span>
                  Only {d.teams.join(" vs. ")} <span className="muted small">{count(true, here)}</span>
                </span>
              </label>
              <label>
                <input type="radio" name="fix-teams" checked={!teams} onChange={() => setTeams(false)} />
                <span>
                  Everything titled {d.title} <span className="muted small">{count(false, here)}</span>
                </span>
              </label>
              <hr />
            </>
          )}
          <label>
            <input type="radio" name="fix-channel" checked={!here} onChange={() => setHere(false)} />
            <span>
              On every channel <span className="muted small">{count(teams, false)}</span>
            </span>
          </label>
          <label>
            <input type="radio" name="fix-channel" checked={here} onChange={() => setHere(true)} />
            <span>
              Only on {d.channel.name} <span className="muted small">{count(teams, true)}</span>
            </span>
          </label>
        </fieldset>
      )}
      <ErrorNote error={action.error} />
      {tried && what !== "name" && <Tried result={tried.result} old={tried.fix !== JSON.stringify(fix)} />}
      <div className="row gap wrap">
        <button className="btn" disabled={!!busy} onClick={onBack}>Back</button>
        <span className="grow muted small">{busy === "try" ? "Working out what would change. This takes some seconds…" : ""}</span>
        {what !== "name" && (
          <>
            <button className="btn" disabled={!ready || !!busy} onClick={() => run("try")}>{busy === "try" ? "Trying…" : tried ? "Try again" : "Try it"}</button>
            <button className="btn primary" disabled={!ready || !!busy} onClick={() => run("save")}>{busy === "save" ? "Saving…" : "Save"}</button>
          </>
        )}
      </div>
    </div>
  );
}
