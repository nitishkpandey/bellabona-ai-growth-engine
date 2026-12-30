import { t } from "../language";

/** The name of the website is easier to read than the address. The link opens the exact page. */
export function Source({ address }: { address: string }) {
  let site = address;
  try {
    site = new URL(address).hostname.replace(/^www\./, "");
  } catch {
    // Then the address itself is shown.
  }
  return (
    <a className="source" href={address} target="_blank" rel="noopener noreferrer" title={address}>
      {site}
      <span className="hidden"> {t("(opens in a new tab)")}</span>
    </a>
  );
}
