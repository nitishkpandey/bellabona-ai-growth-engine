import { useState } from "react";

import { Page } from "../components/layout/Page";
import { shown, type AdRow, type AdsAnswer } from "../features/creatives/api";
import { Thumbnail } from "../features/creatives/Thumbnail";
import { current, t } from "../language";
import type { Language, Text } from "../language";
import { adUrl } from "../routes/route";

const different = (ads: AdRow[], part: (ad: AdRow) => string) =>
  new Set(ads.map(part).filter(Boolean)).size;
const SPOKEN: Record<Language, Text> = {
  en: "English ads ({number})",
  de: "German ads ({number})",
};

export function CreativesPage() {
  // Until somebody chooses, the ads are those in the language of the page.
  const [chosen, setChosen] = useState<Language | null>(null);
  return (
    <Page<AdsAnswer>
      section="creatives"
      url="/api/v1/creatives/"
      list="creatives"
      title={() => t("Creatives")}
    >
      {({ creatives }) => {
        const inLanguage = (language: Language) => creatives.filter((ad) => ad.language === language);
        const wanted = chosen ?? current();
        const language = inLanguage(wanted).length ? wanted : wanted === "en" ? "de" : "en";
        const ads = inLanguage(language);
        return (
          <>
            <h1>{t("Creatives")}</h1>
            <p className="intro">
              {t(
                "Finished ads. A person reads each one before it is released. No ad is published from here.",
              )}
            </p>
            {creatives.length === 0 && (
              <p className="empty">
                {t("No ads yet. Start the app again: it draws them if they are missing.")}
              </p>
            )}
            {creatives.length > 0 && (
              <div className="tabs" role="group" aria-label={t("Language of the ads")}>
                {(["en", "de"] as const).map((name) => (
                  <button
                    type="button"
                    key={name}
                    aria-pressed={name === language}
                    disabled={inLanguage(name).length === 0}
                    onClick={() => setChosen(name)}
                  >
                    {t(SPOKEN[name], { number: inLanguage(name).length })}
                  </button>
                ))}
              </div>
            )}
            {ads.length > 0 && (
              <section className="group">
                <h2>
                  {t("{ads} ads, {angles} angles, {formats} formats", {
                    ads: ads.length,
                    angles: different(ads, ({ angle }) => angle),
                    formats: different(ads, ({ format }) => format),
                  })}
                </h2>
                <ul className="ads">
                  {ads.map((ad) => (
                    <OneAd key={ad.id} ad={ad} />
                  ))}
                </ul>
              </section>
            )}
          </>
        );
      }}
    </Page>
  );
}

function OneAd({ ad }: { ad: AdRow }) {
  const { id, creative_id, hook, angle, persona, format, platform, language, released, requests } = ad;
  return (
    <li>
      <Thumbnail ad={ad} />
      <h3>
        <a href={adUrl(id)} lang={language}>
          {hook}
        </a>
      </h3>
      <p>
        {persona}, {t("{format} on {platform}", { format: shown(format), platform: shown(platform) })}
        {angle && <small lang={language}>{angle}</small>}
        <small>{creative_id}</small>
        {!!requests && (
          <small data-requests={requests}>
            {t("Calculator requests: {number}", { number: requests })}
          </small>
        )}
      </p>
      <b data-released={released !== null}>
        {released ? t("Released by {name}", { name: released.by }) : t("Needs review")}
      </b>
    </li>
  );
}
