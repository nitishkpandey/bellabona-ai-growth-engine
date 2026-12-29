import { choose, t, useLanguage } from "../../language";
import type { Language } from "../../language";

const NAMES: Record<Language, string> = { en: "English", de: "Deutsch" };

export function LanguageSwitch() {
  const chosen = useLanguage();
  return (
    <div className="language" role="group" aria-label={t("Language")}>
      {(["en", "de"] as const).map((language) => (
        <button
          type="button"
          key={language}
          lang={language}
          aria-pressed={language === chosen}
          onClick={() => choose(language)}
        >
          {NAMES[language]}
        </button>
      ))}
    </div>
  );
}
