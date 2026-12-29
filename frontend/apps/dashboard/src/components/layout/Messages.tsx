import { messages } from "../../features/messages";

/** What the last form on a Django page or here reported. */
export function Messages() {
  if (messages.length === 0) return null;
  return (
    <ul className="messages" aria-label="Result of your last action">
      {messages.map(({ level, text }, place) => (
        <li key={place} className={level}>
          {text}
        </li>
      ))}
    </ul>
  );
}
