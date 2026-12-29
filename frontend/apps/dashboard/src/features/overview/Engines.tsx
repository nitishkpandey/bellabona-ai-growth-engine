import { t } from "../../language";
import type { Engine } from "./api";

/** The open work of the other engines, over all campaigns. */
export function Engines({ engines }: { engines: Engine[] }) {
  if (engines.length === 0) return null;
  return (
    <section className="engines" aria-labelledby="engines">
      <h2 id="engines">{t("Work in the other engines")}</h2>
      <p>{t("All campaigns together.")}</p>
      <div>
        {engines.map(({ title, url, facts, links }) => (
          <article key={title}>
            <h3>
              <a href={url}>{title}</a>
            </h3>
            <ul>
              {facts.map(({ label, count }) => (
                <li key={label}>
                  {label} <b>{count}</b>
                </li>
              ))}
            </ul>
            {links.map((link) => (
              <a key={link.label} href={link.url}>
                {link.label}
              </a>
            ))}
          </article>
        ))}
      </div>
    </section>
  );
}
