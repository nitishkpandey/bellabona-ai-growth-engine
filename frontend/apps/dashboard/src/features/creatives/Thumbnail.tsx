import { useState } from "react";

/** The first picture of an ad. The server refuses a file that is gone or was changed. */
export function Thumbnail({ address }: { address: string | undefined }) {
  const [failed, setFailed] = useState(false);
  if (!address || failed) {
    return <span className="no-picture">{failed ? "Picture not available" : "Video only"}</span>;
  }
  return (
    <img
      src={address}
      alt=""
      loading="lazy"
      width="270"
      height="270"
      onError={() => setFailed(true)}
    />
  );
}
