import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { FormatType, Formats as FormatsData, FormatsResponse, PreviewResponse, api } from "../api";
import { Badge, ErrorNote, Field, Modal, PageHeader, Toggle, fmtDateTime, useAction, useApi } from "../components/ui";
import { UpdatingNote, useBuildFinished } from "../components/Activity";
import { SortHandle, SortSpacer, moved, useSortable } from "../components/Sortable";
import ArtBuilder, { ArtState } from "../components/ArtBuilder";
import TemplateInput, { VarCatalogContext } from "../components/TemplateInput";

type TemplateKey = keyof FormatType["templates"];

const TEMPLATE_FIELDS: { key: TemplateKey; label: string; hint: string; multiline?: boolean }[] = [
  { key: "title", label: "Title", hint: "Falls back to the original title when it comes out empty." },
  { key: "sub_title", label: "Subtitle", hint: "Left out of the guide when empty." },
  { key: "desc", label: "Description", hint: "Left out of the guide when empty.", multiline: true },
  { key: "icon", label: "Artwork URL", hint: "A full URL, or a path without a leading / that gets the game-thumbs address in front." },
];

const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v));

// The sports types: a sports programme is sorted among them (see SPORTS_HELP), not matched type
// by type.
const GAMES = "sports";
const CLASSICS = "sports_classics";
const REPLAY_IDS = ["sports_game_replays", "sports_event_replays"];
const SPORTS_IDS = [GAMES, "sports_events", ...REPLAY_IDS, CLASSICS, "sports_shows"];

const SPORTS_HELP: Record<string, string> = {
  sports: "Two sides named (“Texans at Steelers”, “Hull KR v St Helens”), a game whose teams aren't known yet, or a league's game broadcast (“NBA Basketball”). Too short to be the whole game, it's highlights or a condensed replay: a Sports Show.",
  sports_events: "Not two sides: a race, tournament round, fight card or the like. Found by these words or categories, after Games. Too short to be the whole event, it's highlights: a Sports Show.",
  sports_game_replays: "A Game marked Repeat, and not Live or New: by its source, the ESPN replay check or its first-aired date. With Classics off, old games come here too. No rules of its own: the Repeat flag decides.",
  sports_event_replays: "An Event marked Repeat, and not Live or New: by its source, the ESPN replay check or its first-aired date. With Classics off, old events come here too. No rules of its own: the Repeat flag decides.",
  sports_classics: "A game or event played at least the number of seasons below ago, by its date when one is known; otherwise by these words or categories.",
  sports_shows: "Checked first: one of these words or categories makes it a show, so “Bills vs. Patriots Postgame” is a show and not the game. Also any sport with no game or event named (SportsCenter, NFL Live). Team variables are left empty.",
};

// Games, Events, the replays and Classics build their artwork with the game-thumbs URL builder.
// Their artwork is part of the one draft and saved with everything else, but the guide preview pane
// shows it as saved (no game-thumbs image loads while editing); the builder's own preview shows the
// draft.
const ART_IDS = [GAMES, "sports_events", ...REPLAY_IDS, CLASSICS];
// The "What to include" switches shown together under Flags.
const FLAG_OPTIONS = ["include_new", "include_live", "include_premiere", "include_previously_shown"];

const artOf = (f: FormatsData | null | undefined, id: string): ArtState => {
  const t = f?.types.find((x) => x.id === id);
  return { art: t?.art ?? null, icon: t?.templates.icon ?? "" };
};

// The type keeps its key order, and fields it didn't have stay out when empty, so artwork put
// back as saved compares equal to the saved type.
const withArt = (f: FormatsData, id: string, a: ArtState): FormatsData => ({
  types: f.types.map((t) => {
    if (t.id !== id) return t;
    const next: FormatType = { ...t, art: a.art, templates: { ...t.templates, icon: a.icon } };
    if (a.art === null && !("art" in t)) delete next.art;
    if (a.icon === "" && !("icon" in t.templates)) delete (next.templates as Partial<FormatType["templates"]>).icon;
    return next;
  }),
});

// The draft with every builder type's artwork as saved: what the guide preview pane shows.
const withSavedArt = (draft: FormatsData, saved: FormatsData): FormatsData =>
  ART_IDS.reduce((f, id) => (f.types.some((t) => t.id === id) ? withArt(f, id, artOf(saved, id)) : f), draft);

const splitList = (s: string) => s.split(",").map((c) => c.trim()).filter(Boolean);
const isSportsType = (t: FormatType) => SPORTS_IDS.includes(t.id);

// The list in units that move together: the sports types are one, every other type its own.
const listUnits = (types: FormatType[]): FormatType[][] => {
  const units: FormatType[][] = [];
  for (const t of types) {
    const last = units[units.length - 1];
    if (isSportsType(t) && last && isSportsType(last[0])) last.push(t);
    else units.push([t]);
  }
  return units;
};

export default function Formats() {
  const server = useApi<FormatsResponse>("/api/formats");
  const [draft, setDraft] = useState<FormatsData | null>(null);
  const [activeId, setActiveId] = useState<string>("sports");
  const [confirmReset, setConfirmReset] = useState(false);
  const save = useAction();
  const [savedNote, setSavedNote] = useState(false);

  useEffect(() => {
    if (server.data && !draft) setDraft(clone(server.data.formats));
  }, [server.data, draft]);

  // Fresh samples after each build: the preview reads the built guide.
  const [builds, setBuilds] = useState(0);
  useBuildFinished(() => setBuilds((n) => n + 1));
  const preview = usePreview(draft && server.data ? withSavedArt(draft, server.data.formats) : null, activeId, builds);
  const dirty = useMemo(() => !!draft && !!server.data && JSON.stringify(draft) !== JSON.stringify(server.data.formats), [draft, server.data]);
  // Types with unsaved edits (rules, templates or artwork), for the dots in the list.
  const editedTypes = useMemo(() => {
    const saved = new Map((server.data?.formats.types ?? []).map((t) => [t.id, JSON.stringify(t)]));
    return new Set((draft?.types ?? []).filter((t) => saved.get(t.id) !== JSON.stringify(t)).map((t) => t.id));
  }, [draft, server.data]);
  useLeaveWarning(dirty);

  // The artwork builder's preview: the whole draft (its artwork, rules and templates) on up to 30
  // listings of the type. The guide preview pane above shows the artwork as saved.
  const isArt = ART_IDS.includes(activeId);
  const artSaved = artOf(server.data?.formats, activeId);
  const artDraft = artOf(draft, activeId);
  const artChanged = JSON.stringify(artDraft) !== JSON.stringify(artSaved);
  const artPreview = usePreview(isArt ? draft : null, activeId, builds, 30);

  // Problems anywhere in the draft, by type: any of them keeps Save off.
  const check = useCheck(draft);
  const problems = check.data ?? [];
  const problemTypes = new Set(problems.map((p) => p.type_id));

  // The list moves in units (the sports block is one); Other stays last and doesn't move.
  const units = listUnits(draft?.types ?? []);
  const other = units.length && units[units.length - 1][0].id === "other" ? units[units.length - 1] : [];
  const movable = other.length ? units.slice(0, -1) : units;
  const sortable = useSortable(movable.length, (from, to) =>
    setDraft((d) => {
      const u = listUnits(d!.types);
      const rest = u[u.length - 1][0].id === "other" ? [u.pop()!] : [];
      return { ...d!, types: [...moved(u, from, to), ...rest].flat() };
    }),
  );

  if (!server.data || !draft) return <div className="muted">{server.error ?? "Loading…"}</div>;
  const meta = server.data;
  const active = draft.types.find((t) => t.id === activeId) ?? draft.types[0];
  const typeButton = (t: FormatType) => (
    <button
      key={t.id}
      className={`type-btn${t.id === active.id ? " active" : ""}${t.id === CLASSICS && t.rules.enabled === false ? " type-off" : ""}`}
      onClick={() => setActiveId(t.id)}
      title={t.id === CLASSICS && t.rules.enabled === false ? "Switched off: classics go to Game Replays and Event Replays" : undefined}
    >
      <span>
        {t.name}
        {problemTypes.has(t.id) ? (
          <span className="dirty-dot problem" title="Has a problem to fix before saving" aria-label="Has a problem" />
        ) : (
          editedTypes.has(t.id) && <span className="dirty-dot" title="Unsaved changes" aria-label="Unsaved changes" />
        )}
      </span>
      <span className="muted small">{preview.data?.counts[t.id] ?? ""}</span>
    </button>
  );

  const updateType = (patch: (t: FormatType) => void) =>
    setDraft((d) => {
      const next = clone(d!);
      const t = next.types.find((x) => x.id === active.id)!;
      patch(t);
      return next;
    });


  const addType = () => {
    const base = clone(meta.defaults.types.find((t) => t.id === "other")!);
    let n = 1;
    while (draft.types.some((t) => t.id === `custom-${n}`)) n++;
    const t: FormatType = { ...base, id: `custom-${n}`, name: `Custom ${n}`, rules: { categories: [], title_pattern: "", has_episode: false } };
    setDraft({ types: [...draft.types.slice(0, -1), t, draft.types[draft.types.length - 1]] });
    setActiveId(t.id);
  };

  const removeType = () => {
    setDraft({ types: draft.types.filter((t) => t.id !== active.id) });
    setActiveId(draft.types[0].id);
  };

  const resetType = () => {
    const def = meta.defaults.types.find((t) => t.id === active.id);
    if (def) updateType((t) => Object.assign(t, clone(def)));
  };

  const setArtDraft = (fn: (v: ArtState) => ArtState) => setDraft((d) => withArt(d!, active.id, fn(artOf(d, active.id))));

  // This type's problems show by its preview (artwork ones in the builder); the other types' above.
  const here = problems.filter((p) => p.type_id === active.id);
  const elsewhere = problems.filter((p) => p.type_id !== active.id);
  const known = new Set(problems.map((p) => p.text));
  const paneProblems = [
    ...here.filter((p) => !(isArt && p.field === "artwork")).map((p) => p.text),
    ...(preview.data?.problems ?? []).filter((p) => !known.has(p)), // one the check can't see, if any
  ];

  const submit = () =>
    save.run(async () => {
      const r = await api.put<{ formats: FormatsData }>("/api/formats", { formats: draft });
      server.setData({ ...meta, formats: r.formats });
      setDraft(clone(r.formats));
      setSavedNote(true);
      window.setTimeout(() => setSavedNote(false), 2500);
    });

  return (
    <>
      <PageHeader
        title="Formats"
        subtitle="Each programme is put in the first content type whose rules match, then that type's templates decide what goes into the guide."
        actions={
          <>
            {savedNote && <span className="muted small">Saved. The guide is rebuilding.</span>}
            {dirty && !savedNote && <span className="muted small">{problems.length ? "Fix the problems below to save" : "Unsaved changes"}</span>}
            <button className="btn" onClick={() => setConfirmReset(true)}>Reset all</button>
            <button className="btn" disabled={!dirty} onClick={() => setDraft(clone(meta.formats))}>Discard changes</button>
            <button className="btn primary" disabled={!dirty || save.busy || problems.length > 0} onClick={submit}>
              {save.busy ? "Saving…" : "Save"}
            </button>
          </>
        }
      />
      <ErrorNote error={save.error} />
      {elsewhere.length > 0 && (
        <div className="note note-error">
          <div>{here.length ? "Other types also have problems to fix before saving:" : "Problems to fix in other types before saving:"}</div>
          <ul className="plain-list problem-list">
            {elsewhere.map((p) => (
              <li key={p.text}>
                <button className="link-btn" onClick={() => p.type_id && setActiveId(p.type_id)}>{p.type}</button>
                {p.field ? ` › ${p.field}` : ""}: {p.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      {!meta.gamethumbs_base_url && (
        <div className="note">
          No game-thumbs address is set, so artwork paths like <code>{"{thumb_path}/thumb.png"}</code> are skipped and the sources' own artwork is used.{" "}
          <Link to="/settings">Set it in Settings</Link> if you run <a href="https://github.com/sethwv/game-thumbs" target="_blank" rel="noreferrer">game-thumbs</a>.
        </div>
      )}

      <VarCatalogContext.Provider value={{ groups: meta.variable_groups, variables: meta.variables, filters: meta.filters }}>
      <div className="formats">
        <aside className="panel type-list">
          <h3>Content types</h3>
          <p className="muted small">
            Checked top to bottom; drag a row to change the order. The sports types move together: a sports programme is sorted among them.
            Counts are programmes in the next two days.
          </p>
          <ol>
            {sortable.arrange(movable).map(({ item, index }) =>
              item.length > 1 || isSportsType(item[0]) ? (
                <li key="sports" {...sortable.row(index, "sports-block")}>
                  <SortHandle {...sortable.handle(index, "the sports types")} />
                  <div className="type-bracket">{item.map(typeButton)}</div>
                </li>
              ) : (
                <li key={item[0].id} {...sortable.row(index, item[0].id === active.id ? "active" : "")}>
                  <SortHandle {...sortable.handle(index, item[0].name)} />
                  {typeButton(item[0])}
                </li>
              ),
            )}
            {other.map((t) => (
              <li key={t.id} className={t.id === active.id ? "active" : ""}>
                <SortSpacer />
                {typeButton(t)}
              </li>
            ))}
          </ol>
          <button className="btn small" onClick={addType}>Add a type</button>
        </aside>

        <TypeEditor
          key={active.id}
          type={active}
          meta={meta}
          update={updateType}
          onReset={meta.defaults.types.some((t) => t.id === active.id) ? resetType : undefined}
          onRemove={active.id.startsWith("custom-") ? removeType : undefined}
          artwork={
            isArt ? (
              <ArtBuilder
                typeName={active.name}
                value={artDraft}
                saved={artSaved}
                defaultArt={meta.defaults.types.find((t) => t.id === active.id)?.art ?? artSaved.art!}
                onChange={setArtDraft}
                baseUrl={meta.gamethumbs_base_url}
                preview={artPreview}
                problems={here.filter((p) => p.field === "artwork").map((p) => p.text)}
              />
            ) : undefined
          }
        />

        <section className="panel preview">
          <div className="row between">
            <h3>Preview: {active.name}</h3>
            {preview.busy && <span className="muted small">Updating…</span>}
          </div>
          {isArt && artChanged && <div className="note small">Artwork shows as saved here; the Artwork preview shows your changes.</div>}
          {paneProblems.length ? (
            <div className="note note-error">
              {paneProblems.map((p) => (
                <div key={p}>{p}</div>
              ))}
            </div>
          ) : null}
          {preview.error && <ErrorNote error={preview.error} />}
          <UpdatingNote what="this preview" />
          {preview.data && preview.data.samples.length === 0 && (
            <p className="muted">
              {preview.data.scanned ? "No upcoming programmes fall into this type." : "No guide built yet. Add sources and channels, then come back."}
            </p>
          )}
          <div className="stack">
            {(preview.data?.samples ?? []).map((s, i) => (
              <div key={i} className="sample">
                <div className="muted small">
                  {s.channel} · {fmtDateTime(s.start)}
                  {s.why && <> · {s.why}</>}
                </div>
                <div className="sample-grid">
                  <div>
                    <span className="sample-label">Source data</span>
                    <SampleFields f={s.before} />
                  </div>
                  <div>
                    <span className="sample-label">In the guide</span>
                    <SampleFields f={s.after} showIcon />
                  </div>
                </div>
                <details className="small">
                  <summary className="muted">Variables for this programme</summary>
                  <div className="var-values">
                    {Object.entries(s.variables).map(([k, v]) => (
                      <div key={k}>
                        <code>{`{${k}}`}</code> <span className="muted">{Array.isArray(v) ? v.join(", ") : String(v)}</span>
                      </div>
                    ))}
                  </div>
                </details>
              </div>
            ))}
          </div>
        </section>
      </div>
      </VarCatalogContext.Provider>

      {confirmReset && (
        <Modal title="Reset all formats?" onClose={() => setConfirmReset(false)}>
          <p>Every content type goes back to the built-in rules, templates and artwork, and custom types are removed. Nothing is saved until you press Save.</p>
          <div className="row gap end">
            <button className="btn" onClick={() => setConfirmReset(false)}>Cancel</button>
            <button className="btn danger" onClick={() => (setDraft(clone(meta.defaults)), setActiveId("sports"), setConfirmReset(false))}>Reset</button>
          </div>
        </Modal>
      )}
    </>
  );
}

// Unsaved changes: closing or reloading the tab asks (the browser's own prompt), and so does
// following a link elsewhere in the app.
function useLeaveWarning(dirty: boolean) {
  useEffect(() => {
    if (!dirty) return;
    const onUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    const onClick = (e: MouseEvent) => {
      const a = (e.target as Element | null)?.closest?.("a[href]") as HTMLAnchorElement | null;
      if (!a || a.target === "_blank" || a.hasAttribute("download") || e.ctrlKey || e.metaKey || e.shiftKey) return;
      const url = new URL(a.href, window.location.href);
      if (url.origin !== window.location.origin || url.pathname === window.location.pathname) return;
      if (!window.confirm("You have unsaved format changes. Leave without saving them?")) {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    window.addEventListener("beforeunload", onUnload);
    document.addEventListener("click", onClick, true); // before the router's own handler
    return () => {
      window.removeEventListener("beforeunload", onUnload);
      document.removeEventListener("click", onClick, true);
    };
  }, [dirty]);
}

type FormatProblem = { type_id: string | null; type: string; field: string | null; message: string; text: string };

// The whole draft checked for problems: cheap (no programmes are read), so it runs on every edit.
function useCheck(draft: FormatsData | null) {
  const [data, setData] = useState<FormatProblem[] | null>(null);
  const body = draft ? JSON.stringify({ formats: draft }) : null;
  useEffect(() => {
    if (!body) return;
    let cancelled = false;
    const t = window.setTimeout(() => {
      api.post<{ problems: FormatProblem[] }>("/api/formats/check", JSON.parse(body)).then(
        (r) => !cancelled && setData(r.problems),
        () => undefined, // the save itself still checks
      );
    }, 350);
    return () => {
      cancelled = true;
      window.clearTimeout(t);
    };
  }, [body]);
  return { data };
}

// Previews remembered per page visit, until the next build or for ten minutes (programmes end, as
// on the server): a type already looked at with the same draft shows again at once.
const PREVIEWS_KEPT = 60;
const PREVIEW_KEEP_MS = 10 * 60 * 1000;

function usePreview(draft: FormatsData | null, typeId: string, builds: number, limit = 8) {
  const [data, setData] = useState<PreviewResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const formats = draft ? JSON.stringify(draft) : null;
  const body = formats ? JSON.stringify({ formats: draft, type_id: typeId, limit }) : null;
  const seen = useRef(new Map<string, { r: PreviewResponse; at: number }>());
  const lastFormats = useRef<string | null>(null);
  const seenFor = useRef(builds);
  useEffect(() => {
    if (!body) return;
    if (seenFor.current !== builds) {
      seen.current.clear(); // a new guide
      seenFor.current = builds;
    }
    // Only an edit waits for typing to pause; opening the page or picking a type asks at once.
    const edited = lastFormats.current !== null && lastFormats.current !== formats;
    lastFormats.current = formats;
    const known = seen.current.get(body);
    if (known && Date.now() - known.at < PREVIEW_KEEP_MS) {
      setData(known.r);
      setError(null);
      setBusy(false);
      return;
    }
    let cancelled = false;
    setBusy(true);
    const t = window.setTimeout(() => {
      api.post<PreviewResponse>("/api/formats/preview", JSON.parse(body)).then(
        (r) => {
          if (seenFor.current === builds) {
            seen.current.delete(body); // so it counts as the newest
            seen.current.set(body, { r, at: Date.now() });
            if (seen.current.size > PREVIEWS_KEPT) seen.current.delete(seen.current.keys().next().value!);
          }
          if (cancelled) return;
          setData(r);
          setError(null);
          setBusy(false);
        },
        (e) => !cancelled && (setError(e.message), setBusy(false)),
      );
    }, edited ? 350 : 0);
    return () => {
      cancelled = true;
      window.clearTimeout(t);
    };
  }, [body, builds]);
  return { data, error, busy };
}

function SampleFields({ f, showIcon }: { f: PreviewResponse["samples"][number]["before"]; showIcon?: boolean }) {
  return (
    <div className="sample-fields">
      {showIcon && f.icon && <img src={f.icon} alt="" className="sample-icon" loading="lazy" />}
      <strong>{f.title || <span className="muted">no title</span>}</strong>
      {f.sub_title && <div>{f.sub_title}</div>}
      {f.desc && <div className="muted small clamp">{f.desc}</div>}
      {f.categories && f.categories.length > 0 && <div className="muted small">{f.categories.join(" · ")}</div>}
      {showIcon && f.icon && (
        <div className="muted small ellipsis" title={f.icon}>
          {f.icon}
        </div>
      )}
    </div>
  );
}

function TypeEditor({ type, meta, update, onReset, onRemove, artwork }: {
  type: FormatType;
  meta: FormatsResponse;
  update: (fn: (t: FormatType) => void) => void;
  onReset?: () => void;
  onRemove?: () => void;
  /** The artwork builder, in place of the Artwork URL template. */
  artwork?: ReactNode;
}) {
  const fields = artwork ? TEMPLATE_FIELDS.filter((f) => f.key !== "icon") : TEMPLATE_FIELDS;
  const options = Object.entries(meta.options);
  const toggle = ([k, label]: [string, string]) => (
    <Toggle key={k} checked={!!type.options[k]} onChange={(v) => update((t) => void (t.options[k] = v))} label={label} />
  );
  const [cats, setCats] = useState((type.rules.categories ?? []).join(", "));
  const isOther = type.id === "other";
  const isSports = SPORTS_IDS.includes(type.id);
  const isReplays = REPLAY_IDS.includes(type.id);
  const classicsOff = type.id === CLASSICS && type.rules.enabled === false;
  const joined = (type.rules.categories ?? []).join(", ");
  useEffect(() => setCats(joined), [joined]); // e.g. after "Reset to default"
  const joinedWords = (type.rules.words ?? []).join(", ");
  const [words, setWords] = useState(joinedWords);
  useEffect(() => setWords(joinedWords), [joinedWords]);

  return (
    <section className="panel stack-lg type-editor">
      <div className="row gap between">
        <Field label="Name">
          <input value={type.name} onChange={(e) => update((t) => void (t.name = e.target.value))} />
        </Field>
        <div className="row gap">
          {onReset && <button className="btn small" onClick={onReset}>Reset to default</button>}
          {onRemove && <button className="btn small danger" onClick={onRemove}>Remove type</button>}
        </div>
      </div>

      <div className="stack">
        <h4>{isSports ? "Sorting" : "Matches when any of these is true"}</h4>
        {isSports && (
          <div className="note small">
            <p>
              A programme is sport when it has a category of any of the sports types, its title matches the Games pattern, or it names two teams of a
              league. It's then sorted, first match wins: Sports Shows words or categories, then Classics, then fight cards to Events, then Games, then
              Events words or categories, and anything left is a Sports Show. Words count when they're in the title or subtitle, outside team names. A
              Game or Event as short as its type's limit or shorter becomes a Sports Show, unless it's marked Live or New (coverage joined in progress);
              Classics keep their short packages. A Game or Event marked Repeat, and not Live or New, is a Game Replay or an Event Replay; with
              Classics switched off, so is a classic.
            </p>
            <p>
              <strong>{type.name}:</strong> {SPORTS_HELP[type.id]}
            </p>
          </div>
        )}
        {type.id === CLASSICS && (
          <>
            <Toggle
              checked={!classicsOff}
              onChange={(v) => update((t) => void (t.rules.enabled = v))}
              label="Use Classics"
              hint="Off: classics go to Game Replays and Event Replays instead, and the settings below aren't used."
            />
            <Field label="A classic when played at least this many seasons ago" hint="2: before last season. Seasons starting in July for the NFL, NBA, NHL, college and European soccer; calendar years for MLB, MLS, WNBA and events without a league.">
              <input
                type="number"
                min={1}
                max={50}
                style={{ width: "7em" }}
                disabled={classicsOff}
                value={type.rules.seasons ?? 2}
                onChange={(e) => update((t) => void (t.rules.seasons = Math.min(50, Math.max(1, Math.round(Number(e.target.value) || 2)))))}
              />
            </Field>
          </>
        )}
        {isReplays ? null : isOther ? (
          <>
            <p className="muted small">
              Everything no other type matches, and paid programming: a listing with one of these categories comes here before any other type is
              checked, and so do the other airings of its title. Some sources put them at the end of the description, as in "(Consumer, Shopping)".
            </p>
            <Field label="Paid programming categories" hint="Comma separated, not case sensitive. Leave empty to turn this off.">
              <input
                value={cats}
                onChange={(e) => setCats(e.target.value)}
                onBlur={() => update((t) => void (t.rules.categories = splitList(cats)))}
              />
            </Field>
          </>
        ) : (
          <>
            <Field
              label={type.id === GAMES ? "Categories that make a programme sport" : "Category is one of"}
              hint={
                type.id === GAMES
                  ? "Comma separated, not case sensitive. A category here, or in any other sports type, makes a programme sport; it's then sorted. These don't make it a Game: two sides named do."
                  : isSports
                    ? "Comma separated, not case sensitive. Also makes a programme sport."
                    : "Comma separated, not case sensitive. Compared with each programme's categories."
              }
            >
              <input
                value={cats}
                onChange={(e) => setCats(e.target.value)}
                onBlur={() => update((t) => void (t.rules.categories = splitList(cats)))}
              />
            </Field>
            {isSports && type.id !== GAMES && (
              <Field label="Words in the title or subtitle" hint="Comma separated, not case sensitive, whole words: “now” matches “NHL Now”, not “Snow”. Reset to default restores the built-in list.">
                <textarea className="mono" rows={3} value={words} onChange={(e) => setWords(e.target.value)} onBlur={() => update((t) => void (t.rules.words = splitList(words)))} />
              </Field>
            )}
            {(type.id === GAMES || type.id === "sports_events") && (
              <Field
                label={type.id === GAMES ? "Highlights or condensed replay: this many minutes or shorter" : "Highlights: this many minutes or shorter"}
                hint="Becomes a Sports Show. 0 turns this off. Not used for listings marked Live or New."
              >
                <input
                  type="number"
                  min={0}
                  max={600}
                  style={{ width: "7em" }}
                  value={type.rules.short_minutes ?? 0}
                  onChange={(e) => update((t) => void (t.rules.short_minutes = Math.max(0, Math.round(Number(e.target.value) || 0))))}
                />
              </Field>
            )}
            {(!isSports || type.id === GAMES) && (
              <Field label="Title matches (regular expression)" hint={isSports ? "Optional. Not case sensitive. Makes a programme sport; it's then sorted like the rest." : "Optional. Not case sensitive."}>
                <input className="mono" value={type.rules.title_pattern ?? ""} onChange={(e) => update((t) => void (t.rules.title_pattern = e.target.value))} />
              </Field>
            )}
            {!isSports && (
              <Toggle checked={type.rules.has_episode ?? false} onChange={(v) => update((t) => void (t.rules.has_episode = v))} label="It has episode information" hint="A season, episode number or subtitle." />
            )}
          </>
        )}
      </div>

      <div className="stack">
        <h4>Templates</h4>
        <p className="muted small">Click into a field for the variables and filters it can use, or type <code>{"{"}</code> or <code>|</code> for suggestions.</p>
        {fields.map((f) => (
          <Field key={f.key} label={f.label} hint={f.hint}>
            <TemplateInput
              kind={f.key === "icon" ? "url" : "text"}
              fieldName={f.label}
              multiline={f.multiline}
              value={type.templates[f.key]}
              onChange={(v) => update((t) => void (t.templates[f.key] = v))}
            />
          </Field>
        ))}
      </div>

      {artwork}

      <div className="stack">
        <h4>What to include</h4>
        <div className="grid-2">{options.filter(([k]) => !FLAG_OPTIONS.includes(k)).map(toggle)}</div>
        <div className="muted small">Flags</div>
        <div className="grid-2">{FLAG_OPTIONS.filter((k) => k in meta.options).map((k) => toggle([k, meta.options[k]]))}</div>
        <Field label="Always add this category" hint={<>Helps players like Plex, Emby and Jellyfin recognise the type. {type.extra_category ? <Badge tone="info">{type.extra_category}</Badge> : null}</>}>
          <input value={type.extra_category} onChange={(e) => update((t) => void (t.extra_category = e.target.value))} placeholder="None" />
        </Field>
      </div>
    </section>
  );
}
