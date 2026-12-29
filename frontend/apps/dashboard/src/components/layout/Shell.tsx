import type { ReactNode } from "react";

import type { Frame, Section } from "../../features/staffApi";
import { t } from "../../language";
import { StaffForm } from "../StaffForm";
import { LanguageSwitch } from "./LanguageSwitch";

/** The frame of every dashboard page. The sections come from the server, as in the admin. */
interface Props {
  frame: Frame | null;
  section: Section;
  children: ReactNode;
}

export function Shell({ frame, section, children }: Props) {
  // "page" is this very page, "true" a page inside the section.
  const here = (url: string) => (url === window.location.pathname ? "page" : "true");
  return (
    <>
      <a className="skip" href="#content">
        {t("Skip to the content")}
      </a>
      <header className="bar">
        <p className="product">
          {t("Growth engine CRM")} <span>{t("simulation only")}</span>
        </p>
        <LanguageSwitch />
        {frame && (
          <StaffForm action={frame.logout_url}>
            <span>{frame.name}</span>
            <button type="submit">{t("Sign out")}</button>
          </StaffForm>
        )}
      </header>
      <nav aria-label={t("Growth engine")}>
        <ul>
          {(frame?.sections ?? []).map(({ key, label, url }) => (
            <li key={key}>
              <a href={url} aria-current={key === section ? here(url) : undefined}>
                {label}
              </a>
            </li>
          ))}
        </ul>
      </nav>
      <main id="content" tabIndex={-1}>
        {children}
      </main>
    </>
  );
}
