import { useState } from "react";

import { t } from "../../language";
import type { AdRow } from "./api";

/** The first picture or frame of an ad. The server refuses a file that is gone or was changed. */
export function Thumbnail({ ad }: { ad: AdRow }) {
  const [failed, setFailed] = useState(false);
  const [picture, video] = [ad.pictures[0], ad.videos[0]];
  if (failed || !(picture ?? video)) {
    return <span className="no-picture">{t("Picture not available")}</span>;
  }
  if (!picture) {
    return <video src={video} preload="metadata" muted onError={() => setFailed(true)} />;
  }
  return (
    <img
      src={picture}
      alt=""
      loading="lazy"
      width="270"
      height="270"
      onError={() => setFailed(true)}
    />
  );
}
