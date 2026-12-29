// The Rules page's league names: each league's name and sport in the guide, with what the formats show.
import { useEffect, useRef, useState } from "react";
import { GuideLeagues, LeagueRow, LeagueShows, api } from "../api";
import { ErrorNote, useApi } from "./ui";


export const sameLeague = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();

type Props = {
  label: string;
  hint: string;
  rows: LeagueRow[];
  added: string; // the page's added leagues, which can be renamed too
  build: number;
  onChange: (rows: LeagueRow[]) => void;
  go: number; // changes when the last row should be gone to
};

export function LeagueTable({ label, hint, rows, added, build, onChange, go }: Props) {
  const [typed, setTyped] = useState("");
  const [ask, setAsk] = useState(false); // "Add" with nothing typed
  const box = useRef<HTMLDivElement>(null);
  const [adding, setAdding] = useState(0);
  // Straight to typing a name for the league just added.
  useEffect(() => {
    if (!go && !adding) return;
    const names = box.current?.querySelectorAll<HTMLInputElement>(".league-name");
    (names?.length ? names[names.length - 1] : box.current?.querySelector<HTMLInputElement>(".entries-add input"))?.focus();
  }, [go, adding]);

  // What each row shows, by its own text: while an answer is on its way, a row keeps its last one.
  const [shows, setShows] = useState<Record<string, LeagueShows>>({});
  const [error, setError] = useState<string | null>(null);
  const asked = JSON.stringify({ rows, added_leagues: added });
  useEffect(() => {
    if (!rows.length) return;
    let current = true;
    const t = window.setTimeout(() => {
      api
        .post<LeagueShows[]>("/api/rules/leagues/shows", JSON.parse(asked))
        .then((got) => {
          if (!current) return;
          setShows(Object.fromEntries(got.map((x, i) => [rows[i].league.toLowerCase(), x])));
          setError(null);
        })
        .catch((e) => current && setError((e as Error).message));
    }, 200);
    return () => {
      current = false;
      window.clearTimeout(t);
    };
  }, [asked]);

  const edit = (i: number, d: Partial<LeagueRow>) => onChange(rows.map((r, n) => (n === i ? { ...r, ...d } : r)));
  const add = (name: string) => {
    const league = name.trim().replace(/\s+/g, " ");
    if (!league) {
      setAsk(true);
      return box.current?.querySelector<HTMLInputElement>(".entries-add input")?.focus();
    }
    if (!rows.some((r) => sameLeague(r.league, league))) onChange([...rows, { league, name: "", sport: true }]);
    setTyped("");
    setAdding((n) => n + 1);
  };

  return (
    <div className="field league-names" ref={box}>
      <span className="field-label">{label}</span>
      {rows.length > 0 && (
        <div className="table-wrap">
          <table className="table compact league-table">
            <thead>
              <tr>
                <th>League</th>
                <th>Your name</th>
                <th>Add the sport</th>
                <th>{"{league_name}"} shows</th>
                <th>{"{league_title}"} shows</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => {
                const x = shows[r.league.toLowerCase()];
                return (
                  <tr key={r.league}>
                    <td className="league-of">{r.league}</td>
                    <td data-label="Your name">
                      <input className="league-name" value={r.name} maxLength={120} placeholder="Same" aria-label={`Your name for ${r.league}`} onChange={(e) => edit(i, { name: e.target.value })} />
                    </td>
                    {x && !x.known ? (
                      <td colSpan={3} className="muted">
                        The app doesn't know this league, so this does nothing. Check its spelling, or add it to Added leagues below.
                      </td>
                    ) : (
                      <>
                        <td data-label="Add the sport">
                          <label className="league-sport" title={x && !x.sport ? "No sport is ever added after this league's name" : undefined}>
                            <input type="checkbox" checked={x?.sport === null ? false : r.sport} disabled={!x?.sport} aria-label={`Add the sport after ${r.league}`} onChange={(e) => edit(i, { sport: e.target.checked })} />
                            <span className={x?.sport ? "" : "muted"}>{x ? x.sport ?? "Never added" : ""}</span>
                          </label>
                        </td>
                        <td data-label="{league_name} shows">{x?.name}</td>
                        <td data-label="{league_title} shows">{x && (x.title ? <strong>{x.title}</strong> : <span className="muted">Nothing</span>)}</td>
                      </>
                    )}
                    <td className="league-remove">
                      <button type="button" className="btn small" aria-label={`Remove ${r.league}`} title="Remove" onClick={() => onChange(rows.filter((_, n) => n !== i))}>✕</button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <ErrorNote error={error} />
      <span className="field-hint">{hint}</span>
      <div className="entries-add">
        <input
          value={typed}
          maxLength={120}
          placeholder="Find or add a league"
          aria-label="Find or add a league to rename"
          spellCheck={false}
          onChange={(e) => { setTyped(e.target.value); setAsk(false); }}
          onKeyDown={(e) => {
            if (e.key !== "Enter") return;
            e.preventDefault();
            add(typed);
          }}
        />
        <button type="button" className="btn small" onClick={() => add(typed)}>Add</button>
      </div>
      <div className="small muted entries-said" aria-live="polite">{ask && "Type a league first."}</div>
      <Suggestions key={build} from="names" label="Leagues in your guide. Click one to change it:" used={rows.map((r) => r.league)} find={typed} onAdd={add} />
    </div>
  );
}

/** What the guide has that a list could use, to click into it. */
export function Suggestions({ from, label, used, find = "", onAdd }: { from: keyof GuideLeagues; label: string; used: string[]; find?: string; onAdd: (name: string) => void }) {
  const { data, error } = useApi<GuideLeagues>("/api/rules/leagues");
  const found = (data?.[from] ?? []).filter((x) => x.name.toLowerCase().includes(find.trim().toLowerCase()) && !used.some((u) => sameLeague(u, x.name)));
  if (error) return <ErrorNote error={error} />;
  if (!found.length) return null;
  return (
    <div className="rule-suggest">
      <span className="muted">{label}</span>
      <div className="row wrap">
        {found.map((x) => (
          <button key={x.name} type="button" className="btn small" onClick={() => onAdd(x.name)}>
            {x.name} <span className="muted">{x.count.toLocaleString()}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
