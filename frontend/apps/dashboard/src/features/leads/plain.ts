import { day } from "../../language";

/** The backend's own names, such as office_or_hr_vacancy, as words, and its dates as dates. */
export const plain = (text: string) =>
  text.replaceAll("_", " ").replace(/\b\d{4}-\d\d-\d\d\b/g, day);
