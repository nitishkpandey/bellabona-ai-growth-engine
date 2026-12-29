import { messages } from "../../features/messages";
import { current, t } from "../../language";

/** What the last form on a Django page or here reported. */
export function Messages() {
  if (messages.length === 0) return null;
  return (
    <ul className="messages" aria-label={t("Result of your last action")}>
      {messages.map((message, place) => (
        <li key={place} className={message.level}>
          {message[current()]}
        </li>
      ))}
    </ul>
  );
}
