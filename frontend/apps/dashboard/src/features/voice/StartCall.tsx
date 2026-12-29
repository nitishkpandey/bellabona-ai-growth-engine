import { useState } from "react";

import { StaffForm } from "../../components/StaffForm";
import { t, useLanguage } from "../../language";
import type { Language } from "../../language";
import type { Start } from "./api";

/** The spoken language follows that of the page until somebody chooses another one. */
export function StartCall({ start }: { start: Start }) {
  const page = useLanguage();
  const [chosen, setChosen] = useState<Language | null>(null);
  const radio = (language: Language) => (
    <input
      type="radio"
      name="language"
      value={language}
      checked={(chosen ?? page) === language}
      onChange={() => setChosen(language)}
    />
  );
  return (
    <StaffForm action={start.url}>
      <fieldset>
        <legend>{t("Practise a call as an invented prospect")}</legend>
        <p>
          {t(
            "The call page, the spoken replies and the summary on it are in the language you choose here. Nobody is called.",
          )}
        </p>
        <p>
          <b>{t("Spoken language")}</b>
        </p>
        <label>{radio("en")} English</label>
        <label>{radio("de")} Deutsch</label>
        <button className="main">
          {t("Start a simulated call for {city}, {persona}", {
            city: start.city,
            persona: start.persona,
          })}
        </button>
      </fieldset>
    </StaffForm>
  );
}
