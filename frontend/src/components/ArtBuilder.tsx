import { useEffect, useRef, useState } from "react";
import { ArtImage, ArtSetup, PreviewResponse } from "../api";
import TemplateInput from "./TemplateInput";
import { Artwork, ErrorNote, Field, Toggle, fmtDateTime } from "./ui";

/** A type's artwork as saved together: whether it's used, and the URL builder's setup, or (art null) its own template. */
export type ArtState = { on: boolean; art: ArtSetup | null; icon: string };

type Params = ArtSetup["params"];
type ParamKey = keyof Params;
type Part = "league" | "team1" | "team2";

// The images each game-thumbs option is for (as in backend/app/formatting/artwork.py).
const PARAM_IMAGES: Record<ParamKey, ArtImage[]> = {
  aspect: ["thumb", "cover"],
  style: ["thumb", "cover", "logo"],
  logo: ["thumb", "cover", "logo"],
  badge: ["thumb", "cover", "logo"],
  mode: ["thumb", "cover", "logo"],
  size: ["logo"],
  trim: ["logo"],
  variant: ["logo"],
  fallback: ["thumb", "cover", "logo"],
};

const IMAGES: { value: ArtImage; label: string; hint: string }[] = [
  { value: "thumb", label: "Thumb", hint: "Landscape, 4:3 by default" },
  { value: "cover", label: "Cover", hint: "Portrait, 3:4 by default" },
  { value: "logo", label: "Logo", hint: "Logos on a transparent background" },
];

const ASPECTS: Record<ArtImage, string[]> = { thumb: ["4-3", "16-9", "1-1"], cover: ["3-4", "9-16", "1-1"], logo: [] };
const STYLES: Record<ArtImage, number[]> = { thumb: [1, 2, 3, 4, 5, 6, 98, 99], cover: [1, 2, 3, 4, 5, 6, 98, 99], logo: [1, 2, 3, 4, 5, 6] };

export default function ArtBuilder({
  typeName,
  value,
  saved,
  defaultArt,
  onChange,
  baseUrl,
  withArtwork,
  fallback,
  onFallback,
  preview,
  problems,
}: {
  typeName: string;
  value: ArtState;
  saved: ArtState;
  defaultArt: ArtSetup;
  /** Called with an update of the latest draft, so changes made in quick succession all count. */
  onChange: (fn: (v: ArtState) => ArtState) => void;
  /** The game-thumbs address, the same for every type. */
  baseUrl: string;
  /** Whether the type's listings get artwork at all (What to include › Artwork). */
  withArtwork: boolean;
  /** Whether the source's artwork is used without one from here. */
  fallback: boolean;
  onFallback: (v: boolean) => void;
  preview: { data: PreviewResponse | null; busy: boolean; error: string | null };
  /** This type's artwork problems. */
  problems: string[];
}) {
  const dirty = JSON.stringify(value) !== JSON.stringify(saved);
  const art = value.art;
  // The builder's setup while "Write my own" is on, so switching back keeps unsaved changes.
  const lastArt = useRef<ArtSetup | null>(null);

  const updateArt = (fn: (a: ArtSetup) => Partial<ArtSetup>) => onChange((v) => (v.art ? { ...v, art: { ...v.art, ...fn(v.art) } } : v));
  const setArt = (patch: Partial<ArtSetup>) => updateArt(() => patch);
  const setParam = <K extends ParamKey>(k: K, v: Params[K] | undefined) =>
    updateArt((a) => {
      const params = { ...a.params };
      if (v === undefined || v === "") delete params[k];
      else params[k] = v;
      return { params };
    });
  // Options another image doesn't take are dropped, as the server would.
  const setImage = (image: ArtImage) =>
    updateArt((a) => ({ image, params: Object.fromEntries(Object.entries(a.params).filter(([k]) => PARAM_IMAGES[k as ParamKey].includes(image))) as Params }));
  const partInput = (part: Part, label: string, placeholder: string) => (
    <TemplateInput
      kind="part"
      fieldName={label}
      disabled={art?.auto}
      value={art?.[part] ?? ""}
      placeholder={placeholder}
      onChange={(v) => setArt({ [part]: v } as Partial<ArtSetup>)}
    />
  );


  return (
    <div className="stack art-builder">
      <div className="row gap between">
        <h4>Artwork</h4>
        {value.on && <div className="seg">
          <button type="button" className={`seg-btn${art ? " active" : ""}`} onClick={() => onChange((v) => (v.art ? v : { ...v, art: lastArt.current ?? saved.art ?? defaultArt }))}>
            URL builder
          </button>
          <button type="button" className={`seg-btn${art ? "" : " active"}`} onClick={() =>
              onChange((v) => {
                if (v.art) lastArt.current = v.art;
                return { ...v, art: null };
              })
            }>
            Write my own
          </button>
        </div>}
      </div>

      <Toggle
        checked={value.on}
        onChange={(on) => onChange((v) => (on ? { ...v, on, art: v.art ?? (v.icon.trim() ? null : defaultArt) } : saved.on ? { ...v, on } : saved))}
        label={`Use game-thumbs for ${typeName}`}
        hint={value.on ? undefined : value.art || value.icon.trim() ? "Its setup is kept for when you turn it on again." : "Starts from the standard setup when you turn it on."}
      />
      <Toggle
        checked={fallback}
        onChange={onFallback}
        label="Use the source's artwork"
        hint={value.on ? "When there's none from game-thumbs for a listing." : undefined}
      />
      {!withArtwork ? (
        <p className="note small">{typeName} get no artwork, because Artwork is off under What to include.</p>
      ) : (
        !value.on && <p className="note small">{fallback ? "Listings use their source's artwork." : "Listings get no artwork."}</p>
      )}

      {value.on && <>

      {art ? (
        <>
          <Toggle
            checked={art.auto}
            onChange={(v) => setArt({ auto: v })}
            label="Automatic league and teams"
            hint="Each name is checked with game-thumbs, as {thumb_path} is: the right team (else the teams' own league), or just the league's picture when the teams aren't known or would show the wrong team."
          />
          <div className={`grid-3 art-parts${art.auto ? " off" : ""}`}>
            <Field label="League">{partInput("league", "League", "{league}")}</Field>
            <Field label="Team 1">{partInput("team1", "Team 1", "{away_team}")}</Field>
            <Field label="Team 2">{partInput("team2", "Team 2", "{home_team}")}</Field>
          </div>
          {!art.auto && (
            <div className="muted small">
              Plain text (<code>nfl</code>) or variables (click into a field for them), encoded for the URL for you. Leave both teams empty for the league's
              picture.
            </div>
          )}

          <div className="stack-sm">
            <span className="field-label">Image</span>
            <div className="seg">
              {IMAGES.map((o) => (
                <button key={o.value} type="button" title={o.hint} className={`seg-btn${art.image === o.value ? " active" : ""}`} onClick={() => setImage(o.value)}>
                  {o.label}
                </button>
              ))}
            </div>
            <span className="field-hint">{IMAGES.find((o) => o.value === art.image)?.hint}</span>
          </div>

          <div className="grid-3">
            {art.image !== "logo" && (
              <Field label="Aspect">
                <select value={art.params.aspect ?? ""} onChange={(e) => setParam("aspect", e.target.value)}>
                  <option value="">Default ({ASPECTS[art.image][0].replace("-", ":")})</option>
                  {ASPECTS[art.image].map((a) => (
                    <option key={a} value={a}>
                      {a.replace("-", ":")}
                    </option>
                  ))}
                </select>
              </Field>
            )}
            <Field label="Style">
              <select value={art.params.style ?? ""} onChange={(e) => setParam("style", e.target.value ? Number(e.target.value) : undefined)}>
                <option value="">Default (1)</option>
                {STYLES[art.image].map((s) => (
                  <option key={s} value={s}>
                    {s >= 98 ? `${s} (community)` : s}
                  </option>
                ))}
              </select>
            </Field>
            <BoolField label="League logo" value={art.params.logo} def={art.image !== "logo"} onChange={(v) => setParam("logo", v)} />
            <Field label="Teams shown as">
              <select value={art.params.mode ?? ""} onChange={(e) => setParam("mode", e.target.value)}>
                <option value="">Default (the league's)</option>
                <option value="default">Logos</option>
                <option value="name">Names</option>
              </select>
            </Field>
            <BoolField label="Fallback for unknown teams" value={art.params.fallback} def={false} onChange={(v) => setParam("fallback", v)} />
            {art.image === "logo" && (
              <>
                <Field label="Size">
                  <select value={art.params.size ?? ""} onChange={(e) => setParam("size", e.target.value ? Number(e.target.value) : undefined)}>
                    <option value="">Default (1024)</option>
                    {[256, 512, 1024, 2048].map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </select>
                </Field>
                <BoolField label="Trim" value={art.params.trim} def={true} onChange={(v) => setParam("trim", v)} />
                <Field label="Variant">
                  <select value={art.params.variant ?? ""} onChange={(e) => setParam("variant", e.target.value)}>
                    <option value="">Default (light)</option>
                    <option value="light">Light</option>
                    <option value="dark">Dark</option>
                  </select>
                </Field>
              </>
            )}
          </div>
          <Field label="Badge" hint="Optional. Up to 4, comma separated: HD, 4K, PLAYOFFS, ESPN, or a rank like 10; add @tl, @tr, @bl or @br to place one. Variables work here too.">
            <TemplateInput kind="part" fieldName="Badge" value={art.params.badge ?? ""} placeholder="HD@tr" onChange={(v) => setParam("badge", v)} />
          </Field>
        </>
      ) : (
        <Field label="Artwork URL" hint="A full URL, or a path without a leading / that gets the game-thumbs address in front. {thumb_path} is the checked league/away/home path.">
          <TemplateInput kind="url" fieldName="Artwork URL" value={value.icon} onChange={(icon) => onChange((v) => ({ ...v, icon }))} />
        </Field>
      )}

      {problems.length > 0 && (
        <div className="note note-error">
          {problems.map((p) => (
            <div key={p}>{p}</div>
          ))}
        </div>
      )}

      <ArtPreview typeName={typeName} builder={!!art} baseUrl={baseUrl} preview={preview} />

      <div className="row gap end">
        {dirty && <span className="muted small">Unsaved artwork changes · saved with the page's Save</span>}
        <button type="button" className="btn" disabled={!dirty} onClick={() => onChange(() => saved)} title={`Back to ${typeName}'s last saved artwork`}>
          Reset
        </button>
      </div>
      </>}
    </div>
  );
}

function BoolField({ label, value, def, onChange }: { label: string; value?: boolean; def: boolean; onChange: (v: boolean | undefined) => void }) {
  return (
    <Field label={label}>
      <select value={value === undefined ? "" : value ? "on" : "off"} onChange={(e) => onChange(e.target.value === "" ? undefined : e.target.value === "on")}>
        <option value="">Default ({def ? "on" : "off"})</option>
        <option value="on">On</option>
        <option value="off">Off</option>
      </select>
    </Field>
  );
}

function ArtPreview({ typeName, builder, baseUrl, preview }: {
  typeName: string;
  builder: boolean;
  baseUrl: string;
  preview: { data: PreviewResponse | null; busy: boolean; error: string | null };
}) {
  const samples = preview.data?.samples ?? [];
  const keyOf = (s: (typeof samples)[number]) => `${s.channel}|${s.start}`;
  const [picked, setPicked] = useState("");
  const sample = samples.find((s) => keyOf(s) === picked) ?? samples[0];
  const url = sample ? (builder ? sample.art : sample.after.icon) : null;

  return (
    <div className="art-preview stack-sm">
      <div className="row between">
        <span className="field-label">Preview</span>
        {preview.busy && <span className="muted small">Updating…</span>}
      </div>
      {preview.error && <ErrorNote error={preview.error} />}
      {preview.data && samples.length === 0 ? (
        <p className="muted small">No upcoming {typeName} listings in the next two days to try it on.</p>
      ) : (
        sample && (
          <>
            <select value={keyOf(sample)} onChange={(e) => setPicked(e.target.value)}>
              {samples.map((s) => (
                <option key={keyOf(s)} value={keyOf(s)}>
                  {[s.before.title, s.before.sub_title].filter(Boolean).join(" — ")} · {s.channel} · {fmtDateTime(s.start)}
                </option>
              ))}
            </select>
            {url ? (
              <>
                <div className="art-url mono small">
                  {url}{" "}
                  <a href={url} target="_blank" rel="noreferrer">
                    Open
                  </a>
                </div>
                <ArtImg url={url} />
              </>
            ) : (
              <p className="muted small">
                {!baseUrl
                  ? "Set the game-thumbs address at the top of the page to see the artwork."
                  : builder
                    ? "No game-thumbs artwork for this listing (no league found). The source's artwork is used if “Use the source's artwork” is on."
                    : "The template gives no artwork for this listing."}
              </p>
            )}
          </>
        )
      )}
    </div>
  );
}

function ArtImg({ url }: { url: string }) {
  const [state, setState] = useState<"loading" | "ok" | "error">("loading");
  useEffect(() => setState("loading"), [url]);
  return (
    <div className="art-frame">
      {state === "loading" && <span className="muted small">Loading the image…</span>}
      {state === "error" && <span className="small art-error">game-thumbs didn't return an image for this URL. Open it to see why.</span>}
      <Artwork key={url} src={url} hidden={state !== "ok"} onLoad={() => setState("ok")} onError={() => setState("error")} />
    </div>
  );
}
