import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, ChannelLogo, LogoBackground, LogoCheck, LogoChoice, LogoChoices, LogoVia } from "../api";
import { ErrorNote, Modal, useAction } from "./ui";

/** The logo setting that gave a channel its logo, in words; null when it's the sources' own. */
export function logoVia(via: LogoVia | undefined): string | null {
  switch (via) {
    case "newest":
      return "Gracenote's newest version (\"Use the newest Gracenote logos\")";
    case "newest_dark":
      return "Gracenote's newest version for dark backgrounds (\"Use the newest Gracenote logos\")";
    case "newest_light":
      return "Gracenote's newest version for light backgrounds (\"Use the newest Gracenote logos\")";
    case "station":
      return "the local station's own logo (\"Use local stations' own logos\")";
    case "prefer_iptv":
      return "iptv-org's logo, ranked ahead of its sources' (\"Use iptv-org before your sources\")";
    case "fill":
      return "iptv-org's logo, since none of its sources has one (\"Use iptv-org for missing logos\")";
    default:
      return null;
  }
}

/** What the guide gives a channel, in words. */
export function logoHow(logo: ChannelLogo): string {
  const via = logoVia(logo.via);
  if (via) return `Automatic: ${via}`;
  switch (logo.how) {
    case "auto":
      return "Automatic: its best-ranked logo that's easy to see";
    case "source":
      return "Picked from a source";
    case "upload":
      return "Your upload";
    case "url":
      return "From an address you gave";
    case "iptv":
      return "Picked from iptv-org";
    case "fill":
      return "Filled in from iptv-org: none of its sources has one";
    case "none":
      return "No logo, as chosen";
    case "missing":
      return "No logo: none of its sources has one";
  }
}

/** A channel's logo in the table: the image on a tile like the player's guide, or a dash. One a logo setting gave it
 * (newest Gracenote, iptv-org's) has a mark in its corner. */
export function LogoThumb({ logo }: { logo?: ChannelLogo }) {
  const [broken, setBroken] = useState(false);
  useEffect(() => setBroken(false), [logo?.url]);
  if (!logo?.url) return <span className="logo-thumb none" title={logo ? logoHow(logo) : undefined}>—</span>;
  return (
    <span className={`logo-thumb ${broken ? "broken" : ""}`} title={broken ? "This logo doesn't load" : logoHow(logo)}>
      {broken ? "!" : <img src={logo.url} alt="" loading="lazy" onError={() => setBroken(true)} />}
      {logo.via && <LogoMark />}
    </span>
  );
}

/** The corner mark on a logo that a logo setting gave the channel. */
export function LogoMark() {
  return <span className="logo-mark" aria-hidden="true" />;
}

type Option = { key: string; choice: LogoChoice | null; url: string | null; label: string; detail?: string; check?: LogoCheck; why?: string | null };
type SourceLogo = LogoChoices["sources"][number];

const year = (at: number | null) => (at ? new Date(at * 1000).getFullYear() : null);

/** Which source's logo an entry is, by name: the best-ranked one that's on. */
function sourceName(e: SourceLogo) {
  return (e.sources.find((s) => s.enabled) ?? e.sources[0]).name;
}

/** How a source tile's image relates to the logo the source gives, in words. */
function sourceDetail(e: SourceLogo): string {
  const y = year(e.uploaded);
  switch (e.kind) {
    case "given":
      return `As the source gives it${y ? ` · ${y} version` : ""}`;
    case "twin":
      return `Its version for ${e.twin === "light" ? "light" : "dark"} backgrounds${y ? ` · ${y}` : ""}`;
    case "newest":
      return ["Newest version", y, e.series === "l" ? "made for light backgrounds" : e.series === "d" ? "made for dark backgrounds" : null]
        .filter(Boolean)
        .join(" · ");
    case "newest_dark":
      return ["Newest for dark backgrounds", y].filter(Boolean).join(" · ");
    case "newest_light":
      return ["Newest for light backgrounds", y].filter(Boolean).join(" · ");
  }
}

/** What a check found that matters, in words. */
function checkNote(check: LogoCheck | undefined, background: LogoBackground): { text: string; error: boolean } | null {
  if (check?.ok === false) return { text: "Doesn't load for players", error: true };
  if (check?.[background]) return { text: `Hard to see on a ${background} guide`, error: false };
  return null;
}

function keyOf(choice: LogoChoice | null, data: LogoChoices): string {
  if (!choice) return "auto";
  switch (choice.kind) {
    case "source": {
      // Several sources can share one image: the pick is that image's entry (or its twin's).
      const entry = data.sources.find((e) => !e.newest && e.twin === (choice.twin || false) && e.sources.some((s) => s.id === choice.source_id));
      return entry ? `source:${entry.url}` : `source:${choice.source_id}`;
    }
    case "upload":
      return `upload:${choice.file}`;
    case "url":
    case "iptv":
      return `${choice.kind}:${choice.url}`;
    case "none":
      return "none";
  }
}

function size(w: number | null, h: number | null) {
  return w && h ? `${w}×${h}` : null;
}

/** Choose a channel's logo: automatic, one of its sources', iptv-org's, an upload or an address, or none. */
export default function LogoPicker({ channel, onClose, onSaved }: { channel: { id: number; name: string }; onClose: () => void; onSaved: () => void }) {
  const [data, setData] = useState<LogoChoices | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [staged, setStaged] = useState<LogoChoice | null | undefined>(undefined); // undefined: unchanged
  const [address, setAddress] = useState("");
  const [broken, setBroken] = useState<Set<string>>(new Set());
  const file = useRef<HTMLInputElement>(null);
  const save = useAction();

  const load = () => api.get<LogoChoices>(`/api/channels/${channel.id}/logos`).then(setData, (e) => setLoadError(e.message));
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [channel.id]);

  if (!data) {
    return (
      <Modal title={`Logo · ${channel.name}`} onClose={onClose} wide>
        {loadError ? <ErrorNote error={loadError} /> : <p className="muted">Loading…</p>}
      </Modal>
    );
  }

  // Automatic: the best-ranked readable logo of a source that's on (the server decides; see logos.py).
  const autoUrl = data.auto.url;
  const autoEntry = data.sources.find((e) => e.url === autoUrl);
  const firstOn = data.sources.find((e) => e.sources.some((s) => s.enabled));
  const autoIptv = !autoEntry && data.iptv.some((l) => l.url === autoUrl);
  const bestRanked = !!firstOn && !!autoEntry?.sources.some((s) => s.enabled && firstOn.sources.some((f) => f.id === s.id && f.enabled));
  const autoDetail = autoEntry
    ? (autoEntry.kind === "given"
        ? `Now ${sourceName(autoEntry)}'s logo`
        : autoEntry.kind === "twin"
          ? `Now ${sourceName(autoEntry)}'s logo, its version for ${data.background} backgrounds`
          : autoEntry.kind === "newest"
            ? "Now Gracenote's newest version"
            : `Now Gracenote's newest version for ${data.background} backgrounds`) +
      (data.auto.via === "station" ? ": the station's own" : bestRanked ? "" : ": easier to see than better-ranked sources' logos")
    : data.auto.via === "station"
      ? "Now the station's own, from tv-logos"
    : autoIptv && data.auto.how === "auto"
      ? "Now iptv-org's: “Use iptv-org before your sources” is on"
      : data.auto.how === "fill"
        ? "Now iptv-org's: none of its sources has one"
        : "None of its sources has one";

  // A newest version is picked as its address: a pick stays exactly as picked.
  const fromSources: Option[] = data.sources.map((e) => ({
    key: e.newest ? `url:${e.url}` : `source:${e.url}`,
    choice: e.newest
      ? { kind: "url", url: e.url }
      : e.twin
        ? { kind: "source", source_id: e.source_id, xmltv_id: e.xmltv_id, twin: e.twin }
        : { kind: "source", source_id: e.source_id, xmltv_id: e.xmltv_id },
    url: e.url,
    // Labelled by where the image comes from: the source, or Gracenote for a newer version of its logo.
    label: e.newest ? "Gracenote · newer version" : e.sources.map((s) => `${s.name} #${s.rank}${s.enabled ? "" : " (off)"}`).join(", "),
    detail: sourceDetail(e),
    check: e.check,
    why: e.why,
  }));
  const fromStations: Option[] = data.stations.map((l) => ({
    key: `url:${l.url}`,
    choice: { kind: "url", url: l.url },
    url: l.url,
    label: `tv-logos · ${l.name}`,
    detail: "The local station's own",
    check: l.check,
    why: l.why,
  }));
  const listed = new Set([...fromSources, ...fromStations].map((o) => o.key));
  // Gracenote's newer versions go with iptv-org's, in the row of logos from logo sites.
  const sourceOwn = fromSources.filter((o) => o.key.startsWith("source:"));
  const newer = fromSources.filter((o) => !o.key.startsWith("source:"));
  const fromIptv: Option[] = data.iptv.map((l) => ({
    key: `iptv:${l.url}`,
    choice: { kind: "iptv", url: l.url },
    url: l.url,
    label: `iptv-org · ${l.name}${l.feed ? ` (${l.feed})` : ""}`,
    detail: [size(l.width, l.height), l.format, l.match === "name" ? "matched by name" : null].filter(Boolean).join(" · "),
    check: l.check,
    why: l.why,
  }));
  const own: Option[] = [];
  const saved = data.choice;
  if (saved?.kind === "upload") own.push({ key: keyOf(saved, data), choice: saved, url: `/logos/${saved.file}`, label: "Your upload" });
  if (saved?.kind === "url" && !listed.has(keyOf(saved, data))) own.push({ key: keyOf(saved, data), choice: saved, url: saved.url, label: "Your address", detail: saved.url });
  if (staged?.kind === "url" && keyOf(staged, data) !== keyOf(saved, data) && !listed.has(keyOf(staged, data)))
    own.push({ key: keyOf(staged, data), choice: staged, url: staged.url, label: "Your address", detail: staged.url });

  const current = keyOf(saved, data);
  const chosen = staged === undefined ? current : keyOf(staged, data);
  const dirty = staged !== undefined && chosen !== current;

  const submit = () =>
    save.run(async () => {
      await api.put(`/api/channels/${channel.id}/logo`, { choice: staged ?? null });
      onSaved();
      onClose();
    });

  const upload = (f: File) =>
    save.run(async () => {
      const form = new FormData();
      form.append("file", f);
      await api.post(`/api/channels/${channel.id}/logo/upload`, form);
      setStaged(undefined);
      await load();
      onSaved();
    });

  const useAddress = () => {
    const url = address.trim();
    if (/^https?:\/\/\S+$/i.test(url)) {
      setStaged({ kind: "url", url });
      setAddress("");
    }
  };

  const tile = (o: Option) => {
    const found = o.url && broken.has(o.url) ? { text: "Doesn't load", error: true } : checkNote(o.check, data.background);
    return (
      <button key={o.key} type="button" className={`logo-tile ${chosen === o.key ? "active" : ""}`} onClick={() => setStaged(o.choice)} aria-pressed={chosen === o.key}>
        <Previews url={o.url} broken={!!o.url && broken.has(o.url)} onBroken={(u) => setBroken((s) => new Set(s).add(u))} />
        <span className="logo-tile-label">{o.label}</span>
        {o.detail && <span className="muted small">{o.detail}</span>}
        {o.why && <span className={`small ${o.url === autoUrl ? "accent-text" : "muted"}`}>{o.why}</span>}
        {found && <span className={found.error ? "error-text small" : "warn-text small"}>{found.text}</span>}
      </button>
    );
  };

  return (
    <Modal title={`Logo · ${channel.name}`} onClose={onClose} wide>
      <div className="row gap logo-current">
        <Previews url={data.current.url} broken={!!data.current.url && broken.has(data.current.url)} onBroken={(u) => setBroken((s) => new Set(s).add(u))} />
        <div>
          <div>{logoHow(data.current)}</div>
          {data.current.via && (
            <div className="muted small">
              <span className="logo-mark inline" aria-hidden="true" /> A logo setting chose this one: change it in <Link to="/settings#logos">Settings › Logos</Link>, or pick a logo below.
            </div>
          )}
          {data.current.note && <div className="note small">{data.current.note}</div>}
        </div>
      </div>

      <div className="logo-grid">
        {tile({ key: "auto", choice: null, url: autoUrl, label: "Automatic", detail: autoDetail })}
        {tile({ key: "none", choice: { kind: "none" }, url: null, label: "No logo" })}
      </div>

      <p className="muted small">
        Automatic uses the first logo that loads and is easy to see on a {data.background} guide, going by the order of the channel's sources.
        {data.auto.via === "station" && " “Use local stations' own logos” is on, so its station's logo comes first."}
        {data.prefer_iptv && " “Use iptv-org before your sources” is on, so Gracenote logos come first, then iptv-org's, then the rest."}
      </p>

      <section className="stack-sm">
        <h4>From its sources</h4>
        {sourceOwn.length ? <div className="logo-grid">{sourceOwn.map(tile)}</div> : <p className="muted small">None of its sources has a logo for it.</p>}
        {data.unmapped.length > 0 && data.sources.length > 0 && (
          <p className="muted small">No logo from {data.unmapped.map((u) => `${u.name} #${u.rank}`).join(", ")}.</p>
        )}
      </section>

      <section className="stack-sm">
        <h4>{data.stations.length > 0 ? "From Gracenote, iptv-org and tv-logos" : "From Gracenote and iptv-org"}</h4>
        {fromStations.length + newer.length + fromIptv.length > 0 && <div className="logo-grid">{[...fromStations, ...newer, ...fromIptv].map(tile)}</div>}
        {!fromIptv.length && (
          <p className="muted small">
            {data.iptv_list.channels ? "No match in iptv-org's list for this channel." : "iptv-org's list hasn't been downloaded yet; it's fetched a minute after the app starts, then daily."}
          </p>
        )}
      </section>

      <section className="stack-sm">
        <h4>Your own</h4>
        {own.length > 0 && <div className="logo-grid">{own.map(tile)}</div>}
        <div className="row gap wrap">
          <input ref={file} type="file" accept="image/png,image/jpeg,image/webp,image/svg+xml" hidden onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = ""; // the same file can be picked again
            if (f) upload(f);
          }} />
          <button type="button" className="btn small" disabled={save.busy} onClick={() => file.current?.click()} title="PNG, JPEG, WebP or SVG, up to 2 MB. Used as soon as it's uploaded.">
            Upload and use an image…
          </button>
          <input className="grow" spellCheck={false} value={address} onChange={(e) => setAddress(e.target.value)} onKeyDown={(e) => e.key === "Enter" && useAddress()} placeholder="Or an image's address: https://…" />
          <button type="button" className="btn small" disabled={!/^https?:\/\/\S+$/i.test(address.trim())} onClick={useAddress}>
            Use this address
          </button>
        </div>
        {!data.has_address && (
          <p className="muted small">
            An uploaded logo is linked from the guide through this app's address, which isn't set: set it in <Link to="/settings#dispatcharr">Settings › Dispatcharr</Link>.
          </p>
        )}
      </section>

      {data.dispatcharr && (
        <section className="stack-sm">
          <h4>In Dispatcharr now</h4>
          <div className="logo-grid">
            <div className="logo-tile static">
              <Previews url={data.dispatcharr} broken={broken.has(data.dispatcharr)} onBroken={(u) => setBroken((s) => new Set(s).add(u))} />
              <span className="muted small">To compare. This app doesn't change Dispatcharr's logos.</span>
            </div>
          </div>
        </section>
      )}

      <p className="muted small">
        Players that get the guide through Dispatcharr show these logos once Dispatcharr applies logos from the EPG for the EPG Alligator source (an option on that source in Dispatcharr).
      </p>

      <ErrorNote error={save.error} />
      <div className="row gap end">
        <button className="btn" onClick={onClose}>
          Cancel
        </button>
        <button className="btn primary" disabled={!dirty || save.busy} onClick={submit}>
          {save.busy ? "Saving…" : "Save logo"}
        </button>
      </div>
    </Modal>
  );
}

/** A logo on a dark and a light background, so one that only works on one of them shows. */
function Previews({ url, broken, onBroken }: { url: string | null; broken: boolean; onBroken: (url: string) => void }) {
  return (
    <span className="logo-previews">
      {(["dark", "light"] as const).map((bg) => (
        <span key={bg} className={`logo-bg ${bg}`}>
          {url && !broken ? <img src={url} alt="" loading="lazy" onError={() => onBroken(url)} /> : <span className="muted small">{url ? "!" : "—"}</span>}
        </span>
      ))}
    </span>
  );
}
