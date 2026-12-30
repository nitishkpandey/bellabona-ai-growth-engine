import { t } from "../../language";
import type { Campaign, Engine } from "./api";

interface Props {
  engines: Engine[];
  /** Of the campaign on this page. */
  forecast: Campaign["forecast"];
}

/** The open work of the other engines in numbers. The drafts are those that the link opens. */
export function Engines({ engines, forecast }: Props) {
  if (engines.length === 0 && !forecast) return null;
  return (
    <section className="engines" aria-labelledby="engines">
      <h2 id="engines">{t("All engines in numbers")}</h2>
      <div>
        {engines.map(({ title, url, facts, links }) => (
          <article key={title}>
            <h3>
              <a href={url}>{title}</a>
            </h3>
            <ul>
              {facts.filter(({ count }, place) => count > 0 || place === 0).map(({ label, count }) => (
                <li key={label}>
                  <b>{count}</b> {label}
                </li>
              ))}
            </ul>
            {links.map((link) => (
              <a key={link.label} className="second" href={link.url}>
                {link.label}
              </a>
            ))}
          </article>
        ))}
        {forecast && (
          <article>
            <h3>{t("Forecast, not a result")}</h3>
            <ul>
              <li>
                <b>{forecast.companies}</b>{" "}
                {t("of {target} qualified leads for {spend}", {
                  target: forecast.target,
                  spend: forecast.spend,
                })}
              </li>
            </ul>
          </article>
        )}
      </div>
    </section>
  );
}
