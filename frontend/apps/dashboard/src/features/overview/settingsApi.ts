// GET and POST /api/v1/campaigns/<campaign>/: backend/app/api/v1/campaign_settings.py.
import type { Frame } from "../staffApi";

export interface Choice {
  value: string;
  label: string;
}

/** Everything as it stands in the form. Prices are in euros with the usual decimal mark. */
export interface Settings {
  id: number;
  seen: string;
  city: string;
  persona: string;
  min_employees_at_site: number;
  max_employees_at_site: number | null;
  industries: string[];
  signal_types: string[];
  offer_min_cents: string;
  offer_max_cents: string;
  offer_cta: string;
  weight_local_size: number;
  weight_lunch_gap: number;
  weight_attendance: number;
  weight_signals: number;
  weight_buyer: number;
  weight_delivery: number;
}

export interface SettingsAnswer extends Frame {
  may_change: boolean;
  campaign: Settings;
  choices: {
    cities: string[];
    personas: string[];
    industries: Choice[];
    signal_types: Choice[];
  };
}
