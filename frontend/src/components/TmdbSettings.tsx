import { useState } from "react";
import { Link } from "react-router-dom";
import { FormatsResponse, Settings, api } from "../api";
import { Choice, Field, Toggle, useAction, useApi } from "./ui";

// TMDB in Settings: the key, what's looked up, and how much of TMDB's details are used.

// Games, Events and Classics are games, not shows: TMDB has nothing on them.
const NOT_LOOKED_UP = ["sports", "sports_events", "sports_game_replays", "sports_event_replays", "sports_classics"];

export default function TmdbSettings({ s, set }: { s: Settings; set: (patch: Partial<Settings>) => void }) {
  const formats = useApi<FormatsResponse>("/api/formats");
  const types = (formats.data?.formats.types ?? []).filter((t) => !NOT_LOOKED_UP.includes(t.id));
  const key = (s.tmdb_api_key as string | undefined) ?? "";
  const test = useAction();
  const [tested, setTested] = useState(false);

  const toggleType = (id: string, on: boolean) =>
    set({ tmdb_types: on ? [...s.tmdb_types.filter((t) => t !== id), id] : s.tmdb_types.filter((t) => t !== id) });

  return (
    <div className="stack">
      <Toggle
        checked={s.tmdb_enabled}
        onChange={(v) => set({ tmdb_enabled: v })}
        label="Fill in details from TMDB"
        hint="Looks shows and movies up on The Movie Database and fills in what the sources left empty: episode titles and plots, season and episode numbers, first air dates, genres, cast, ratings and artwork. Answers are kept for days to weeks, so after the first build there are few lookups."
      />
      <div className="grid-2">
        <Field
          label="API key"
          hint={
            <>
              Free with a TMDB account: the API key or the API read access token from{" "}
              <a href="https://www.themoviedb.org/settings/api" target="_blank" rel="noreferrer">TMDB's API settings</a>.
            </>
          }
        >
          <div className="row gap">
            <input
              className="grow"
              type="password"
              value={key}
              onChange={(e) => (set({ tmdb_api_key: e.target.value }), setTested(false))}
              placeholder={s.has_tmdb_api_key ? "Saved (leave blank to keep)" : ""}
              autoComplete="off"
            />
            <button
              className="btn"
              disabled={test.busy || (!key && !s.has_tmdb_api_key)}
              onClick={() => test.run(async () => (await api.post("/api/tmdb/test", { tmdb_api_key: key || null }), setTested(true)))}
            >
              Test
            </button>
          </div>
          {tested && !test.error && <div className="ok-text small">TMDB accepted the key.</div>}
          {test.error && <div className="error-text small">{test.error}</div>}
        </Field>
        <Field label="Language" hint="For plots and titles, e.g. en-US or fr-CA. Its country (US) picks the ratings, like TV-14 or PG-13.">
          <input value={s.tmdb_language} onChange={(e) => set({ tmdb_language: e.target.value })} placeholder="en-US" />
        </Field>
      </div>

      <Field label="Look up these content types" hint="Movies are searched as films, the rest as TV shows. Games, Events and Classics aren't looked up.">
        <div className="row gap wrap">
          {types.map((t) => (
            <label key={t.id} className="check">
              <input type="checkbox" checked={s.tmdb_types.includes(t.id)} onChange={(e) => toggleType(t.id, e.target.checked)} /> {t.name}
            </label>
          ))}
        </div>
      </Field>

      <Field label="Artwork">
        <Choice
          value={s.tmdb_artwork}
          onChange={(v) => set({ tmdb_artwork: v })}
          options={[
            { value: "poster", label: "Poster", hint: "The show's or movie's poster (portrait)." },
            { value: "landscape", label: "Landscape", hint: "The episode's picture when the episode is known, else the show's backdrop." },
            { value: "none", label: "Don't add artwork", hint: "Leave artwork to the sources. Templates can still use {poster}, {backdrop} and {still}." },
          ]}
        />
      </Field>
      <Toggle
        checked={s.tmdb_always_artwork}
        onChange={(v) => set({ tmdb_always_artwork: v })}
        label="Always use TMDB artwork"
        hint="Replace the sources' artwork with TMDB's whenever there's a match. When off, TMDB's only goes where a listing has none."
      />
      <Toggle
        checked={s.tmdb_prefer_details}
        onChange={(v) => set({ tmdb_prefer_details: v })}
        label="Use TMDB's details over the sources'"
        hint="A matched episode's plot, title, season and episode numbers and first air date replace the sources' (a movie's plot and year too). The title, times and live or new flags stay the sources', except that a title holding both the show and the episode (“9-1-1 - Holy Mother of God”) is always split in two. When off, TMDB only fills what's empty."
      />
      <p className="muted small">
        Check and fix what each title matched on the <Link to="/tmdb">TMDB page</Link>. This product uses the TMDB API but is not endorsed or certified by TMDB.
      </p>
    </div>
  );
}
