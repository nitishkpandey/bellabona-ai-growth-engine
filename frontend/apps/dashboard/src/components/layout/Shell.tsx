import type { ReactNode } from "react";

import type { Frame } from "../../features/staffApi";
import { StaffForm } from "../StaffForm";

/** The frame of every dashboard page. The sections come from the server, as in the admin. */
interface Props {
  frame: Frame | null;
  section: string;
  children: ReactNode;
}

export function Shell({ frame, section, children }: Props) {
  // "page" is this very page, "true" a page inside the section.
  const current = (url: string) => (url === window.location.pathname ? "page" : "true");
  return (
    <>
      <a className="skip" href="#content">
        Skip to the content
      </a>
      <header className="bar">
        <p className="product">
          Growth engine CRM <span>simulation only</span>
        </p>
        {frame && (
          <StaffForm action={frame.logout_url}>
            <span>{frame.user}</span>
            <button type="submit">Sign out</button>
          </StaffForm>
        )}
      </header>
      <nav aria-label="Growth engine">
        <ul>
          {(frame?.sections ?? []).map(({ label, url }) => (
            <li key={label}>
              <a href={url} aria-current={label === section ? current(url) : undefined}>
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
