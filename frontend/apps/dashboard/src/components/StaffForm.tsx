import type { ReactNode, SubmitEvent } from "react";

import { currentToken } from "../features/staffApi";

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
