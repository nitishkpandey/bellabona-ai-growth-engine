import { t } from "../language";

/** A run without employers is no mistake. This says why, and what to do. */
export function Nobody({ city }: { city: string }) {
  return (
    <div className="note">
      <p>
        <b>{t("There is no research on {city} yet, so every number is 0.", { city })}</b>
      </p>
      <p>
        {t("Choose a city with research under “Change city or persona”. How to research a new one is in the README.")}
      </p>
    </div>
  );
}
