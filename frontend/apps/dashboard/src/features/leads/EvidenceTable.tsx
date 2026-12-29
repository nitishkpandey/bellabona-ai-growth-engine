import type { Evidence } from "./api";
import { plain } from "./plain";

export function EvidenceTable({ evidence }: { evidence: Evidence[] }) {
  return (
    <table role="table">
      <caption>Evidence used in this run</caption>
      <thead role="rowgroup">
        <tr role="row">
          <th role="columnheader" scope="col">Fact</th>
          <th role="columnheader" scope="col">Found</th>
          <th role="columnheader" scope="col">Applies to</th>
          <th role="columnheader" scope="col">Certainty</th>
          <th role="columnheader" scope="col">Source</th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        {evidence.map((item, place) => (
          <tr role="row" key={place}>
            <th role="rowheader" scope="row">
              {item.field}
            </th>
            <td role="cell" data-label="Found">
              {plain(item.value)}
              {item.event_date && <small>Dated {item.event_date}</small>}
            </td>
            <td role="cell" data-label="Applies to">
              {item.scope}
            </td>
            <td role="cell" data-label="Certainty">
              {item.confidence}
            </td>
            <td role="cell" data-label="Source">
              {item.source ? (
                <a href={item.source} target="_blank" rel="noopener noreferrer">
                  {item.source}
                </a>
              ) : (
                "No link on file"
              )}
              {item.checked_on && <small>Read on {item.checked_on}</small>}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
