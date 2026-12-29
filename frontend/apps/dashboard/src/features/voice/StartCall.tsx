import { StaffForm } from "../../components/StaffForm";
import type { Start } from "./api";

export function StartCall({ start }: { start: Start }) {
  return (
    <StaffForm action={start.url}>
      <fieldset>
        <legend>Practise a call as an invented prospect</legend>
        <p>
          The page, the spoken replies and the summary on it are in the language you choose. Nobody
          is called.
        </p>
        <label>
          <input type="radio" name="language" value="en" /> English
        </label>
        <label>
          <input type="radio" name="language" value="de" defaultChecked /> Deutsch
        </label>
        <button className="main">
          Start a simulated call for {start.city}, {start.persona}
        </button>
      </fieldset>
    </StaffForm>
  );
}
