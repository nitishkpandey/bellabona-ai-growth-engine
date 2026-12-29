import { t } from "../language";

/** A run without employers is no mistake. This says why, and what to do. */
export function Nobody({ city }: { city: string }) {
  return (
    <div className="note">
      <p>
        <b>{t("There is no research on {city} in this database yet, so every number is 0.", { city })}</b>
      </p>
      <p>
        {t("The demo has invented companies for Nürnberg and Bremen. To open it, stop the program with Ctrl+C and start it with ./dev demo.")}
      </p>
    </div>
  );
}
