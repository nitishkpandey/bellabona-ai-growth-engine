import type { ReactNode, SubmitEvent } from "react";

/** The token at this moment: signing in again, also in another tab, replaces it. */
export function currentToken(): string {
  return /(?:^|; )csrftoken=([^;]*)/.exec(document.cookie)?.[1] ?? "";
}

/** A form that Django handles as a normal page change. */
export function StaffForm({ action, children }: { action: string; children: ReactNode }) {
  function addToken(event: SubmitEvent<HTMLFormElement>) {
    const field = event.currentTarget.elements.namedItem("csrfmiddlewaretoken");
    if (field instanceof HTMLInputElement) field.value = currentToken();
  }
  return (
    <form method="post" action={action} onSubmit={addToken}>
      <input type="hidden" name="csrfmiddlewaretoken" />
      {children}
    </form>
  );
}
