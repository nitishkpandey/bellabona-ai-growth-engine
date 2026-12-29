import { Confirmed } from "../../components/Confirmed";
import { Source } from "../../components/Source";
import { day, t } from "../../language";
import { plain } from "./plain";
import type { Contact } from "./api";

interface Props {
  contacts: Contact[];
  mayErase: boolean;
  user: string;
  reload: () => Promise<void>;
}

/** Folded, so that no name of a real person is on the screen by accident. */
export function Contacts({ contacts, mayErase, user, reload }: Props) {
  return (
    <details>
      <summary>{t("Contacts on file: {number}", { number: contacts.length })}</summary>
      <p>
        {contacts.length > 0
          ? t("Named on public business pages. Nobody has been contacted.")
          : t("No person is known here yet.")}
      </p>
      <ul className="contacts">
        {contacts.map((person) => (
          <li key={person.id}>
            <b>{person.name}</b>
            <span>
              {plain(person.role)}
              <small>
                {person.confirmed ? t("Confirmed lunch buyer") : t("Not confirmed as the lunch buyer")}
              </small>
            </span>
            <span>
              {person.source && <Source address={person.source} />}
              <small>{t("Checked on {date}", { date: day(person.checked_on) })}</small>
            </span>
            {mayErase && (
              <Confirmed
                action={t("Erase this person")}
                warning={t("The name is deleted for good, and later research does not bring it back. A name that somebody typed into a draft stays there, so check the drafts too.")}
                url={`/api/v1/contacts/${person.id}/erase/`}
                user={user}
                reload={reload}
              />
            )}
          </li>
        ))}
      </ul>
    </details>
  );
}
