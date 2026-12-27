import { ReactNode, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { api, Settings as SettingsData } from "../api";
import { useActivity } from "../components/Activity";
import { BackupSection } from "../components/Backup";
import DispatcharrForm from "../components/DispatcharrForm";
import NotificationSettings from "../components/NotificationSettings";
import TmdbSettings from "../components/TmdbSettings";
import { AssignSettings, GuideSettings, IgnoreSettings, MergeSettings, settingsProblem } from "../components/SettingsSections";
import { ErrorNote, Field, PageHeader, Toggle, timeAgo, useAction, useApi } from "../components/ui";

export default function Settings() {
  const settings = useApi<SettingsData>("/api/settings");
  // "/settings#merging", from a listing's history: go to that section once it's there.
  const { hash } = useLocation();
  const loaded = !!settings.data;
  useEffect(() => {
    if (loaded && hash) document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [loaded, hash]);
  if (!settings.data) return <div className="muted">{settings.error ?? "Loading…"}</div>;
  return (
    <>
      <PageHeader title="Settings" />
      <div className="stack-lg settings">
        <Section title="Dispatcharr">
          <DispatcharrForm settings={settings.data} onSaved={settings.setData} />
        </Section>
        <DraftSection title="Guide" settings={settings.data} onSaved={settings.setData} render={(s, set) => <GuideSettings s={s} set={set} advanced />} />
        <DraftSection title="Ignored channels" settings={settings.data} onSaved={settings.setData} render={(s, set) => <IgnoreSettings s={s} set={set} />} />
        <DraftSection id="merging" title="Merging" settings={settings.data} onSaved={settings.setData} render={(s, set) => <MergeSettings s={s} set={set} advanced />} />
        <DraftSection
          id="sports"
          title="Sports, artwork and time"
          settings={settings.data}
          onSaved={settings.setData}
          render={(s, set) => (
            <div className="stack">
            <Toggle
              checked={s.espn_fill_tba}
              onChange={(v) => set({ espn_fill_tba: v })}
              label="Fill in TBA teams from ESPN"
              hint="Playoff and championship games are often listed as “Teams TBA” until earlier games are played, and sources rarely update them. ESPN's schedule fills in the teams once they're known. A listing is only changed when exactly one game fits its league, time and network."
            />
            <Toggle
              checked={s.espn_mark_replays}
              onChange={(v) => set({ espn_mark_replays: v })}
              label="Mark replays and live games from ESPN"
              hint="A game that ESPN has on at its listed time (a “Teams TBA” game it filled in included) is live: it is marked Live and New, and a Repeat flag from the source comes off. A game that ESPN doesn't have at its listed time is a replay. It is marked as a repeat, and the date the teams played (their most recent meeting, or their meeting in the season the listing names, like “24/25”) becomes its original air date. Games the source already marks live or dates are left alone. Game listings whose title starts with “Live” are marked live whether this is on or not. Shows in the guide when the listing's format (Game Replays, Event Replays or Classics) includes the original air date and the Repeat flag."
            />
            <Field
              label="Sport naming ({sport} and {league_sport} in Formats)"
              hint="Where you watch uses the US names: “English Premier League Soccer”. Where the league plays uses the name in the league's own country: “English Premier League Football”, but still “MLS Soccer”. Competitions with no single home country (Champions League, World Cup) say Football. Only soccer reads differently. It also steers matchups set to one style per sport: leagues in the US and Canada go “Away at Home” (“LAFC at Galaxy”)."
            >
              <select value={s.sport_naming} onChange={(e) => set({ sport_naming: e.target.value as SettingsData["sport_naming"] })}>
                <option value="viewer">Where you watch (US)</option>
                <option value="league">Where the league plays</option>
              </select>
            </Field>
            <Field
              label="Matchups ({matchup} in Formats)"
              hint="As the listing writes them keeps its order and word: “Lakers at Celtics”, “Arsenal v Chelsea”, “UConn vs. Illinois” (“@” becomes “at”). One style per sport puts the home side first with “v” for soccer, rugby and cricket, and “Away at Home” for everything else; with sport naming set to where the league plays, US and Canadian leagues (MLS) go “Away at Home” too."
            >
              <select value={s.matchup_style} onChange={(e) => set({ matchup_style: e.target.value as SettingsData["matchup_style"] })}>
                <option value="listing">As the listing writes them</option>
                <option value="sport">One style per sport</option>
              </select>
            </Field>
            <Field
              label="Ranks ({matchup_ranked}, {away_team_ranked}, {home_team_ranked} in Formats)"
              hint="How a college team's poll rank reads before its name. Football uses the Playoff rankings once they're out and the AP poll before; basketball the AP poll; hockey, volleyball and lacrosse their one poll. {away_rank} and {home_rank} are always just the number, for art badges such as #{away_rank}@tl."
            >
              <select value={s.rank_style} onChange={(e) => set({ rank_style: e.target.value as SettingsData["rank_style"] })}>
                <option value="hash">#7 Wake Forest</option>
                <option value="no">No. 7 Wake Forest</option>
              </select>
            </Field>
            <Field
              label="Event notes ({event_note} in Formats)"
              hint="What the game is: “Sun Belt Championship”, “NBA Cup - Quarterfinals”, “2nd Test”. Listings write it before the matchup (“Sun Belt Championship: Louisiana Tech at Georgia Southern”); ESPN has its own for games it covers. Whichever comes first here is used, and the other fills in when it has none. Game results (“Liverpool win 6-5 on penalties”) and scheduling memos (“Flex Game: 1/9 or 1/10”) are always left out, and ESPN's notes arrive with the next guide build."
            >
              <select value={s.event_note_source} onChange={(e) => set({ event_note_source: e.target.value as SettingsData["event_note_source"] })}>
                <option value="listing">The listing, ESPN fills gaps</option>
                <option value="espn">ESPN, the listing fills gaps</option>
              </select>
            </Field>
            <Toggle
              checked={s.drop_sponsors}
              onChange={(v) => set({ drop_sponsors: v })}
              label="Drop sponsor names"
              hint="Takes title sponsors out of the titles, subtitles and descriptions of sports listings (Games, Events, Replays, Classics, Sports Shows): “Edward Jones Big 12 Championship” becomes “Big 12 Championship”, “… presented by AT&T” is cut, and sponsored leagues get their own names (“Sky Bet Championship” becomes “EFL Championship”). Other listings are left alone. A name that is only its sponsor stays whole (“ReliaQuest Bowl”), and so do venues (“Capital One Arena”). Game results are always left out of notes."
            />
            {s.drop_sponsors && (
              <div className="stack-sm">
                <Field
                  label="Sponsors to drop"
                  hint="One per line. A sponsor (“Allstate”) is taken out when it comes before an event's own name; type it as listings write it, capitals and all. A line with “=” replaces a sponsored name (“Sky Bet Championship = EFL Championship”). Delete a line to keep that sponsor, or add your own. Sponsors added to the built-in list in later updates show up here on their own, unless you deleted them."
                >
                  <textarea
                    rows={8}
                    value={s.sponsors_to_drop}
                    onChange={(e) => set({ sponsors_to_drop: e.target.value })}
                    placeholder={"Allstate\nSky Bet Championship = EFL Championship"}
                  />
                </Field>
                {s.sponsors_to_drop !== s.sponsors_to_drop_default && (
                  <button type="button" className="link-btn small" onClick={() => set({ sponsors_to_drop: s.sponsors_to_drop_default })}>
                    Reset to default
                  </button>
                )}
              </div>
            )}
            <Field
              label="Full team names"
              hint="For the |fullteams filter in Formats, which gives a game's teams their full names (“Nott'm Forest” becomes “Nottingham Forest”) from ESPN's team lists. Add the ones ESPN doesn't know, one per line: rugby, cricket and non-league clubs. These are used first."
            >
              <textarea
                rows={4}
                value={s.own_team_names}
                onChange={(e) => set({ own_team_names: e.target.value })}
                placeholder={"Plymouth P. = Plymouth Parkway\nKidderminster = Kidderminster Harriers"}
              />
            </Field>
            <div className="grid-2">
              <Field
                label="Game-thumbs address"
                hint={
                  <>
                    Optional. Artwork paths in <Link to="/formats">Formats</Link> that don't start with http:// get this put in front. It goes into the guide as-is, so use an address your
                    players can reach, e.g. <code>http://192.168.1.10:3000</code>.
                  </>
                }
              >
                <input value={s.gamethumbs_base_url} onChange={(e) => set({ gamethumbs_base_url: e.target.value })} placeholder="http://192.168.1.10:3000" />
              </Field>
              <Field label="Time zone" hint="Used when templates show times or dates, e.g. America/New_York.">
                <input value={s.timezone} onChange={(e) => set({ timezone: e.target.value })} placeholder="UTC" />
              </Field>
            </div>
            </div>
          )}
        />
        <DraftSection id="tmdb" title="TMDB" settings={settings.data} onSaved={settings.setData} render={(s, set) => <TmdbSettings s={s} set={set} />} />
        <DraftSection
          title="Output and auto-assign"
          settings={settings.data}
          onSaved={settings.setData}
          render={(s, set) => <AssignSettings s={s} set={set} />}
          extra={<AutoAssignNow settings={settings.data} reload={settings.reload} />}
        />
        <Section title="Notifications">
          <NotificationSettings settings={settings.data} onSaved={settings.setData} />
        </Section>
        <Section title="Login">
          <LoginSettings settings={settings.data} onSaved={settings.reload} />
        </Section>
        <Section title="Backup">
          <BackupSection />
        </Section>
      </div>
    </>
  );
}

function Section({ id, title, children }: { id?: string; title: string; children: ReactNode }) {
  return (
    <section className="panel" id={id}>
      <h3>{title}</h3>
      {children}
    </section>
  );
}

function DraftSection({ id, title, settings, onSaved, render, extra }: {
  id?: string;
  title: string;
  settings: SettingsData;
  onSaved: (s: SettingsData) => void;
  render: (s: SettingsData, set: (p: Partial<SettingsData>) => void) => ReactNode;
  extra?: ReactNode;
}) {
  const [draft, setDraft] = useState(settings);
  const [saved, setSaved] = useState(false);
  const { busy, error, run } = useAction();
  useEffect(() => setDraft(settings), [settings]);
  const changed = Object.fromEntries(Object.entries(draft).filter(([k, v]) => !k.startsWith("has_") && k !== "auto_assign_last" && k !== "auto_assign_previous" && settings[k] !== v));
  const dirty = Object.keys(changed).length > 0;
  const save = () =>
    run(async () => {
      onSaved(await api.put<SettingsData>("/api/settings", changed));
      window.dispatchEvent(new Event("epgagg:status"));
      setSaved(true);
      window.setTimeout(() => setSaved(false), 2000);
    });
  return (
    <Section id={id} title={title}>
      <div className="stack">
        {render(draft, (p) => setDraft((d) => ({ ...d, ...p })))}
        <ErrorNote error={error} />
        <div className="row gap end">
          {extra}
          {saved && <span className="muted small">Saved</span>}
          <button className="btn primary" disabled={!dirty || busy || settingsProblem(draft) !== null} onClick={save}>
            Save
          </button>
        </div>
      </div>
    </Section>
  );
}

function AutoAssignNow({ settings, reload }: { settings: SettingsData; reload: () => void }) {
  const { busy, error, run } = useAction();
  const [started, setStarted] = useState(false);
  const [confirmRestore, setConfirmRestore] = useState(false);
  const last = settings.auto_assign_last;
  const previous = Object.keys(settings.auto_assign_previous ?? {}).length;

  // Show the outcome once an auto-assign or a restore finishes.
  const { data } = useActivity();
  const finished = data?.recent.find((t) => t.key === "auto-assign" || t.key === "restore-guides")?.id;
  const seen = useRef(finished);
  useEffect(() => {
    if (finished !== undefined && finished !== seen.current) {
      seen.current = finished;
      setStarted(false);
      reload();
    }
  }, [finished, reload]);

  if (confirmRestore) {
    return (
      <span className="row gap grow wrap">
        <span className="small">
          Turn auto-assign off and give {previous} channel{previous === 1 ? "" : "s"} back the guide they had in Dispatcharr before?
        </span>
        <button className="btn danger" disabled={busy} onClick={() => run(async () => (await api.post("/api/dispatcharr/restore-guides"), setConfirmRestore(false)))}>
          Put them back
        </button>
        <button className="btn" onClick={() => setConfirmRestore(false)}>Cancel</button>
      </span>
    );
  }
  return (
    <span className="row gap grow wrap">
      {settings.auto_assign_enabled && (
        <button className="btn" disabled={busy || started} onClick={() => run(async () => (await api.post("/api/dispatcharr/auto-assign"), setStarted(true)))}>
          Run auto-assign now
        </button>
      )}
      {previous > 0 && (
        <button className="btn" onClick={() => setConfirmRestore(true)} title="Undo auto-assign for every channel it relinked">
          Put back previous guides
        </button>
      )}
      <span className="muted small">
        {started ? "Running…" : last ? (last.error ? `Last run failed ${timeAgo(last.at)}: ${last.error}` : `Last run ${timeAgo(last.at)}: ${[
              last.assigned ? `${last.assigned} newly linked` : "",
              last.already_linked ? `${last.already_linked} already linked` : "",
              last.skipped_existing ? `${last.skipped_existing} kept their own guide` : "",
            ].filter(Boolean).join(", ") || "nothing to link"}`) : ""}
      </span>
      {error && <span className="error-text small">{error}</span>}
    </span>
  );
}

function LoginSettings({ settings, onSaved }: { settings: SettingsData; onSaved: () => void }) {
  const [enabled, setEnabled] = useState(settings.auth_enabled);
  const [username, setUsername] = useState(settings.auth_username || "admin");
  const [password, setPassword] = useState("");
  const { busy, error, run } = useAction();
  const [done, setDone] = useState(false);
  const save = () =>
    run(async () => {
      await api.post("/api/auth/configure", { enabled, username, password });
      setPassword("");
      setDone(true);
      onSaved();
    });
  return (
    <div className="stack">
      <Toggle checked={enabled} onChange={setEnabled} label="Require a login for the web UI" hint="The guide file stays public so Dispatcharr can read it." />
      {enabled && (
        <div className="grid-2">
          <Field label="Username">
            <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" />
          </Field>
          <Field label={settings.auth_enabled ? "New password" : "Password"} hint={settings.auth_enabled ? "Leave blank to keep the current one." : "At least 8 characters."}>
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
          </Field>
        </div>
      )}
      <ErrorNote error={error} />
      <div className="row gap end">
        {done && <span className="muted small">Saved</span>}
        <button className="btn primary" disabled={busy} onClick={save}>
          Save
        </button>
      </div>
    </div>
  );
}
