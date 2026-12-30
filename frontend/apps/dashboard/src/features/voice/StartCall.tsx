import { useState } from "react";

import { StaffForm } from "../../components/StaffForm";
import { t, useLanguage } from "../../language";
import type { Language } from "../../language";
import type { Start } from "./api";

interface Practised {
  id: number;
  name: string;
}

/** The spoken language follows that of the page until somebody chooses another one. */
export function StartCall({ start, practises }: { start: Start; practises?: Practised }) {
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
      {practises && <input type="hidden" name="practises" value={practises.id} />}
      <fieldset>
        <legend>
          {practises
            ? t("Practise the qualification call")
            : t("Practise a call as an invented prospect")}
        </legend>
        {practises && (
          <p>
            {t(
              "You play the prospect, and nobody at this company is called. The result is kept here, marked as a simulation. It changes neither the score nor the lead.",
            )}
          </p>
        )}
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
          {practises
            ? t("Practise the call for {company}", { company: practises.name })
            : t("Start a simulated call for {city}, {persona}", {
                city: start.city,
                persona: start.persona,
              })}
        </button>
      </fieldset>
    </StaffForm>
  );
}
