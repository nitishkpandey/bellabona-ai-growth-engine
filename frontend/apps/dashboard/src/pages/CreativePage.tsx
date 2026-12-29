import { Page } from "../components/layout/Page";
import { savedAt } from "../components/savedAt";
import type { Ad, AdAnswer, BriefRow } from "../features/creatives/api";
import { Release } from "../features/creatives/Release";
import { plain } from "../features/leads/plain";
import { adUrl, creativesUrl } from "../routes/route";

export function CreativePage({ creative: id }: { creative: string }) {
  return (
    <Page<AdAnswer>
      section="Creatives"
      url={`/api/v1/creatives/${id}/`}
      list="creative"
      title={({ creative }) => creative.creative_id}
    >
      {({ creative: ad, may_release, user }, reload) => (
        <>
          <p className="path">
            <a href={creativesUrl}>All creatives</a>
            {ad.parent && <a href={adUrl(ad.parent.id)}>Made from {ad.parent.creative_id}</a>}
          </p>
          <h1>{ad.creative_id}</h1>
          <p className="intro">
            {ad.persona}, {ad.format} on {ad.platform}. Variant {ad.variant_id}.
          </p>
          <div className="ad">
            <Drawn ad={ad} />
            <div>
              <h2>Texts a person must vouch for</h2>
              <p>No source on file proves these.</p>
              <ul className="claims" lang="de">
                {ad.texts_to_check.map((text) => (
                  <li key={text}>{text}</li>
                ))}
              </ul>
              <p>
                <b data-review>{ad.released ? "Released" : "Needs review"}</b>
                {ad.released && ` by ${ad.released.by}, ${savedAt(ad.released.at)}`}
              </p>
              {may_release && <Release key={user} ad={ad} user={user} reload={reload} />}
              {!may_release && !ad.released && !ad.missing_files && (
                <p>Your account may not release ads.</p>
              )}
            </div>
          </div>
          <Results ad={ad} />
          {ad.experiment.length > 0 && <Rows title="What this variant tests" rows={ad.experiment} />}
          <Rows title="Brief" rows={ad.brief} />
          <p>
            <a href={ad.record}>This ad in the CRM tables</a>
          </p>
        </>
      )}
    </Page>
  );
}

function Drawn({ ad }: { ad: Ad }) {
  return (
    <div className="drawn">
      {ad.pictures.map((address) => (
        <img key={address} src={address} alt={ad.hook} />
      ))}
      {ad.videos.map((address) => (
        <video key={address} src={address} controls muted />
      ))}
      {ad.missing_files && (
        <p className="note">
          Files of this ad are missing or were changed since it was registered, so they are not
          shown and it cannot be released here. Render the batch again.
        </p>
      )}
    </div>
  );
}

function Results({ ad }: { ad: Ad }) {
  if (ad.results_problem) return <p className="note">{ad.results_problem}</p>;
  if (!ad.results) return null;
  return (
    <section>
      <h2>Results and recommendation for {ad.creative_id}</h2>
      {ad.results.length === 0 && <p>No results yet.</p>}
      {ad.results.map((result) => (
        <div className="result" key={result.source}>
          <p className={result.simulated ? "invented" : "note"}>{result.note}</p>
          <p>
            <b>{result.recommendation}.</b> {result.reason}
          </p>
          <p>
            {result.impressions} impressions, {result.clicks ?? "unknown"} clicks,{" "}
            {result.leads ?? "unknown"} leads. Source: {result.source}
          </p>
        </div>
      ))}
    </section>
  );
}

function Rows({ title, rows }: { title: string; rows: BriefRow[] }) {
  return (
    <section>
      <h2>{title}</h2>
      <dl className="brief">
        {rows.map(({ name, texts }) => (
          <div key={name}>
            <dt>{plain(name)}</dt>
            <dd>{texts.join(" / ")}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
