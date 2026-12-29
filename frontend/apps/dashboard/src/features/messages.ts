// What the last action reported. Django writes it into the page, see backend/app/dashboard.py.

interface Message {
  level: string;
  en: string;
  de: string;
}

const written = document.getElementById("messages")?.textContent;

export const messages: Message[] = written ? (JSON.parse(written) as Message[]) : [];
