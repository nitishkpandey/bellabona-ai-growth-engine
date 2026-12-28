import type { ReactNode } from "react";

import type { Overview } from "../../features/overview/api";
import { StaffForm } from "../StaffForm";

/** The frame of every dashboard page. The sections come from the server, as in the admin. */
export function Shell({ overview, children }: { overview: Overview | null; children: ReactNode }) {
  return (
    <>
      <a className="skip" href="#content">
        Skip to the content
      </a>
      <header className="bar">
        <p className="product">
          Growth engine CRM <span>simulation only</span>
        </p>
        {overview && (
          <StaffForm action={overview.logout_url}>
            <span>{overview.user}</span>
            <button type="submit">Sign out</button>
          </StaffForm>
        )}
      </header>
      <nav aria-label="Growth engine">
        <ul>
          {(overview?.sections ?? []).map(({ label, url }) => (
            <li key={label}>
              <a href={url} aria-current={url === window.location.pathname ? "page" : undefined}>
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
