import { Page } from "../components/layout/Page";
import { shown, type Ad, type AdAnswer, type BriefRow } from "../features/creatives/api";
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
          <h1 lang={ad.language}>{ad.hook}</h1>
          <p className="intro">
            {ad.persona}, {t("{format} on {platform}", { format: shown(ad.format), platform: shown(ad.platform) })}. {t("Ad {name}", { name: ad.creative_id })}
          </p>
          <p className="original">
            {ad.language === "de" ? t("Creative language: German") : t("Creative language: English")}{" "}
            {ad.translation && (
              <a href={adUrl(ad.translation.id)}>
                {ad.translation.language === "de"
                  ? t("Show the German version")
                  : t("Show the English version")}
              </a>
            )}
          </p>
          <div className="ad">
            <Drawn ad={ad} />
            <div>
              <h2>{t("Texts a person must vouch for")}</h2>
              <p>{t("No source on file proves these.")}</p>
              <ul className="claims" lang={ad.language}>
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
            <Rows title={t("What this variant tests")} rows={ad.experiment} language={ad.language} />
          )}
          <Rows title={t("Brief")} rows={ad.brief} language={ad.language} />
        </>
      )}
    </Page>
  );
}

function Drawn({ ad }: { ad: Ad }) {
  return (
    <div className="drawn">
      {ad.pictures.map((address) => (
        <img key={address} src={address} alt={ad.hook} lang={ad.language} />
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

function Rows({ title, rows, language }: { title: string; rows: BriefRow[]; language: string }) {
  return (
    <details>
      <summary>{title}</summary>
      <dl className="brief">
        {rows.map(({ name, texts }) => (
          <div key={name}>
            <dt>{plain(name)}</dt>
            <dd lang={language}>{texts.join(" / ")}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}
