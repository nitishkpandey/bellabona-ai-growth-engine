import { t } from "../language";

/** A new installation has no company until somebody brings research in. */
export function NoResearch() {
  return (
    <div data-empty>
      <p className="lead">{t("No company is on file yet.")}</p>
      <p>
        {t(
          "Bring in a research database or research a city. Both are commands and work with this installation at any time. The steps are in the README under “Bring in companies”.",
        )}
      </p>
      <p>{t("Voice, Creatives and the lunch calculator work without companies.")}</p>
    </div>
  );
}
