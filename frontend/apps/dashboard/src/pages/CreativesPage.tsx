import { Page } from "../components/layout/Page";
import type { AdsAnswer } from "../features/creatives/api";
import { Thumbnail } from "../features/creatives/Thumbnail";
import { adUrl } from "../routes/route";

export function CreativesPage() {
  return (
    <Page<AdsAnswer>
      section="Creatives"
      url="/api/v1/creatives/"
      list="creatives"
      title={() => "Creatives"}
    >
      {({ creatives }) => (
        <>
          <h1>Creatives</h1>
          <p className="intro">
            Finished ads. A person reads each one before it is released. No ad is published from
            here.
          </p>
          {creatives.length === 0 && (
            <p className="empty">
              No ads yet. The demo brings four. The README describes how to render a batch.
            </p>
          )}
          <ul className="ads">
            {creatives.map(({ id, creative_id, hook, persona, format, platform, ...ad }) => (
              <li key={id}>
                <Thumbnail address={ad.pictures[0]} />
                <h2>
                  <a href={adUrl(id)}>{creative_id}</a>
                </h2>
                <p>{hook}</p>
                <p>
                  {persona}, {format} on {platform}
                </p>
                <b data-released={ad.released !== null}>
                  {ad.released ? `Released by ${ad.released.by}` : "Needs review"}
                </b>
              </li>
            ))}
          </ul>
        </>
      )}
    </Page>
  );
}
