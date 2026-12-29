import { useState } from "react";
import type { FormEvent, ReactNode } from "react";

import { t } from "../../language";
import type { Text } from "../../language";
import { overviewUrl } from "../../routes/route";
import { change } from "../staffApi";
import type { Choice, Settings, SettingsAnswer } from "./settingsApi";

const WEIGHTS = {
  weight_local_size: "Size of the office",
  weight_lunch_gap: "Lunch gap",
  weight_attendance: "Office days",
  weight_signals: "Buying signals",
  weight_buyer: "Known buyer",
  weight_delivery: "Delivery",
} satisfies Partial<Record<keyof Settings, Text>>;

/** Saving changes the campaign and nothing else. The next step waits on the overview. */
export function SettingsForm({ answer }: { answer: SettingsAnswer }) {
  const { campaign, choices, may_change, user } = answer;
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [another, setAnother] = useState(false);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const typed = new FormData(event.currentTarget);
    if (another) typed.set("city", String(typed.get("another_city") ?? ""));
    typed.delete("another_city");
    const fields = new URLSearchParams([...typed].map(([name, value]) => [name, String(value)]));
    fields.set("seen", campaign.seen);
    fields.set("user", user);
    setBusy(true);
    setProblem("");
    const result = await change(`/api/v1/campaigns/${campaign.id}/save/`, fields);
    if (!result.problem) return window.location.assign(overviewUrl(campaign.id));
    setProblem(result.problem);
    setBusy(false);
  }

  return (
    <form className="settings" onSubmit={save}>
      <fieldset disabled={busy || !may_change}>
        <legend>{t("City and persona")}</legend>
        <div className="fields">
          <Field label="City">
            <select
              name="city"
              defaultValue={campaign.city}
              onChange={(event) => setAnother(event.target.value === "")}
            >
              {choices.cities.map((city) => (
                <option key={city}>{city}</option>
              ))}
              <option value="">{t("Another city…")}</option>
            </select>
          </Field>
          {another && (
            <Field label="Name of the city">
              <input name="another_city" required maxLength={120} autoFocus />
            </Field>
          )}
          <Field label="Persona">
            <select name="persona" defaultValue={campaign.persona}>
              {choices.personas.map((persona) => (
                <option key={persona}>{persona}</option>
              ))}
            </select>
          </Field>
        </div>
        <p>
          {another
            ? t(
                "There is no research on another city yet. Its numbers stay at 0 until companies there are researched.",
              )
            : t("These cities have research on file. The persona decides who the drafts are written for.")}
        </p>
      </fieldset>
      <Save busy={busy} may={may_change} problem={problem} campaign={campaign.id} />
      <details>
        <summary>{t("Which companies fit")}</summary>
        <div className="fields">
          <Field label="Employees at the office, at least">
            <input
              name="min_employees_at_site"
              type="number"
              min="1"
              required
              defaultValue={campaign.min_employees_at_site}
            />
          </Field>
          <Field label="Employees at the office, at most (empty: no limit)">
            <input
              name="max_employees_at_site"
              type="number"
              min="1"
              defaultValue={campaign.max_employees_at_site ?? ""}
            />
          </Field>
        </div>
        <Boxes name="industries" label="Industries" choices={choices.industries} chosen={campaign.industries} />
        <Boxes
          name="signal_types"
          label="Buying signals"
          choices={choices.signal_types}
          chosen={campaign.signal_types}
        />
      </details>
      <details>
        <summary>{t("Price and button")}</summary>
        <div className="fields">
          <Field label="Lowest price per meal in €">
            <input name="offer_min_cents" inputMode="decimal" required defaultValue={campaign.offer_min_cents} />
          </Field>
          <Field label="Highest price per meal in €">
            <input name="offer_max_cents" inputMode="decimal" required defaultValue={campaign.offer_max_cents} />
          </Field>
          <Field label="German button text in ads and on the calculator">
            <input name="offer_cta" lang="de" required defaultValue={campaign.offer_cta} />
          </Field>
        </div>
      </details>
      <details>
        <summary>{t("Points for the qualification, 100 in total")}</summary>
        <div className="fields">
          {(Object.keys(WEIGHTS) as (keyof typeof WEIGHTS)[]).map((name) => (
            <Field key={name} label={WEIGHTS[name]}>
              <input name={name} type="number" min="0" max="100" required defaultValue={campaign[name]} />
            </Field>
          ))}
        </div>
      </details>
    </form>
  );
}

function Save(props: { busy: boolean; may: boolean; problem: string; campaign: number }) {
  return (
    <div className="review">
      <button className="main" disabled={props.busy || !props.may}>
        {t("Save")}
      </button>
      <a href={overviewUrl(props.campaign)}>{t("Cancel")}</a>
      <p role="status">
        {props.problem ||
          (props.may
            ? t("Saving starts no run and sends nothing.")
            : t("Your account may not change this."))}
      </p>
    </div>
  );
}

function Field({ label, children }: { label: Text; children: ReactNode }) {
  return (
    <label className="field">
      <span>{t(label)}</span>
      {children}
    </label>
  );
}

function Boxes(props: { name: string; label: Text; choices: Choice[]; chosen: string[] }) {
  return (
    <div role="group" aria-label={t(props.label)} className="boxes">
      <h3>{t(props.label)}</h3>
      {props.choices.map(({ value, label }) => (
        <label key={value}>
          <input
            type="checkbox"
            name={props.name}
            value={value}
            defaultChecked={props.chosen.includes(value)}
          />
          {label}
        </label>
      ))}
    </div>
  );
}
