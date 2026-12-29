import { Page } from "../components/layout/Page";
import type { Ad, AdAnswer, BriefRow } from "../features/creatives/api";
import { Release } from "../features/creatives/Release";
import { plain } from "../features/leads/plain";
import { number, savedAt, t } from "../language";
import { adUrl, creativesUrl } from "../routes/route";

export function CreativePage({ creative: id }: { creative: string }) {
  return (
    <Page<AdAnswer>
      section="creatives"
      url={`/api/v1/creatives/${id}/`}
      list="creative"
      title={({ creative }) => creative.creative_id}
    >
      {({ creative: ad, may_release, user }, reload) => (
        <>
          <p className="path">
            <a href={creativesUrl}>{t("All creatives")}</a>
            {ad.parent && (
              <a href={adUrl(ad.parent.id)}>
                {t("Made from {name}", { name: ad.parent.creative_id })}
              </a>
            )}
          </p>
          <h1>{ad.creative_id}</h1>
          <p className="intro">
            {ad.persona}, {t("{format} on {platform}", { format: ad.format, platform: ad.platform })}
            {ad.demo && `. ${t("Demo example, not part of the launch batch")}`}
          </p>
          <p className="original">{t("Creative language: German")}</p>
          <dl className="brief">
            <div>
              <dt>{t("Hook")}</dt>
              <dd lang="de">{ad.hook}</dd>
            </div>
            {ad.angle && (
              <div>
                <dt>{t("Angle")}</dt>
                <dd lang="de">{ad.angle}</dd>
              </div>
            )}
          </dl>
          <div className="ad">
            <Drawn ad={ad} />
            <div>
              <h2>{t("Texts a person must vouch for")}</h2>
              <p>{t("No source on file proves these.")}</p>
              <ul className="claims" lang="de">
                {ad.texts_to_check.map((text) => (
                  <li key={text}>{text}</li>
                ))}
              </ul>
              <p>
                <b data-review>{ad.released ? t("Released") : t("Needs review")}</b>
                {ad.released &&
                  ` ${t("by {name}, {time}", {
                    name: ad.released.by,
                    time: savedAt(ad.released.at),
                  })}`}
              </p>
              {may_release && <Release key={user} ad={ad} user={user} reload={reload} />}
              {!may_release && !ad.released && !ad.missing_files && (
                <p>{t("Your account may not release ads.")}</p>
              )}
            </div>
          </div>
          <Results ad={ad} />
          {ad.experiment.length > 0 && (
            <Rows title={t("What this variant tests")} rows={ad.experiment} />
          )}
          <Rows title={t("Brief")} rows={ad.brief} />
          <details>
            <summary>{t("Technical details")}</summary>
            <p>{t("Variant {number}", { number: ad.variant_id })}</p>
            <p>
              <a href={ad.record}>{t("This ad in the CRM tables")}</a>
            </p>
          </details>
        </>
      )}
    </Page>
  );
}

function Drawn({ ad }: { ad: Ad }) {
  return (
    <div className="drawn">
      {ad.pictures.map((address) => (
        <img key={address} src={address} alt={ad.hook} lang="de" />
      ))}
      {ad.videos.map((address) => (
        <video key={address} src={address} controls muted />
      ))}
      {ad.missing_files && (
        <p className="note">
          {t(
            "Files of this ad are missing or were changed since it was registered, so they are not shown and it cannot be released here. Render the batch again.",
          )}
        </p>
      )}
    </div>
  );
}

function Results({ ad }: { ad: Ad }) {
  if (ad.results_problem) return <p className="note">{ad.results_problem}</p>;
  if (!ad.results) return null;
  const count = (value: number | null) => (value === null ? t("unknown") : number(value));
  // What the numbers are worth stays in view while the numbers are folded away.
  const notes = new Map(ad.results.map((result) => [result.note, result.simulated]));
  return (
    <div className="result">
      {[...notes].map(([note, simulated]) => (
        <p className={simulated ? "invented" : "note"} key={note}>
          {note}
        </p>
      ))}
      <details>
        <summary>{t("Results and recommendation for {name}", { name: ad.creative_id })}</summary>
      {ad.results.length === 0 && <p>{t("No results yet.")}</p>}
      {ad.results.map((result) => (
        <div key={result.source}>
          <p>
            <b>{result.recommendation}.</b> {result.reason}
          </p>
          <p>
            {t("{impressions} impressions, {clicks} clicks, {leads} leads. Source: {source}", {
              impressions: number(result.impressions),
              clicks: count(result.clicks),
              leads: count(result.leads),
              source: result.source,
            })}
          </p>
        </div>
      ))}
      </details>
    </div>
  );
}

function Rows({ title, rows }: { title: string; rows: BriefRow[] }) {
  return (
    <details>
      <summary>{title}</summary>
      <dl className="brief">
        {rows.map(({ name, texts }) => (
          <div key={name}>
            <dt>{plain(name)}</dt>
            <dd lang="de">{texts.join(" / ")}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}
