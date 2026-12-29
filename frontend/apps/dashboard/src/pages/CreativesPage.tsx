import { Page } from "../components/layout/Page";
import type { AdRow, AdsAnswer } from "../features/creatives/api";
import { Thumbnail } from "../features/creatives/Thumbnail";
import { t } from "../language";
import { adUrl } from "../routes/route";

const different = (ads: AdRow[], part: (ad: AdRow) => string) =>
  new Set(ads.map(part).filter(Boolean)).size;

export function CreativesPage() {
  return (
    <Page<AdsAnswer>
      section="creatives"
      url="/api/v1/creatives/"
      list="creatives"
      title={() => t("Creatives")}
    >
      {({ creatives }) => {
        const batch = creatives.filter(({ demo }) => !demo);
        const examples = creatives.filter(({ demo }) => demo);
        return (
          <>
            <h1>{t("Creatives")}</h1>
            <p className="intro">
              {t(
                "Finished ads. A person reads each one before it is released. No ad is published from here.",
              )}
            </p>
            <p className="original">{t("Creative language: German")}</p>
            {creatives.length === 0 && (
              <p className="empty">
                {t("No ads yet. The demo brings four. The README describes how to render a batch.")}
              </p>
            )}
            {batch.length > 0 && (
              <Group
                title={t("Launch batch: {ads} ads, {angles} angles, {formats} formats", {
                  ads: batch.length,
                  angles: different(batch, ({ angle }) => angle),
                  formats: different(batch, ({ format }) => format),
                })}
                ads={batch}
              />
            )}
            {examples.length > 0 && (
              <Group title={t("Demo examples: {ads} ads", { ads: examples.length })} ads={examples}>
                <p>
                  {batch.length > 0
                    ? t("Examples of the demo, not part of the launch batch.")
                    : t("Examples of the demo. The launch batch is not registered in this database.")}
                </p>
              </Group>
            )}
          </>
        );
      }}
    </Page>
  );
}

function Group(props: { title: string; ads: AdRow[]; children?: React.ReactNode }) {
  return (
    <section className="group">
      <h2>{props.title}</h2>
      {props.children}
      <ul className="ads">
        {props.ads.map(({ id, creative_id, hook, angle, persona, format, platform, ...ad }) => (
          <li key={id}>
            <Thumbnail address={ad.pictures[0]} />
            <h3>
              <a href={adUrl(id)}>{creative_id}</a>
            </h3>
            <p lang="de">{hook}</p>
            <p>
              {persona}, {t("{format} on {platform}", { format, platform })}
              {angle && <small lang="de">{angle}</small>}
            </p>
            <b data-released={ad.released !== null}>
              {ad.released ? t("Released by {name}", { name: ad.released.by }) : t("Needs review")}
            </b>
          </li>
        ))}
      </ul>
    </section>
  );
}
