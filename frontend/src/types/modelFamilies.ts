// The model-family alias table (TD-027-1): backend/src/schemas/model_families.py.
export interface FamilyAliasRow {
  key: string;
  action: 'set' | 'clear';
  family: string | null;
  reason: string;
  set_by: string;
  origin: string;
  created_at: string | null;
}

export interface FamilyPreview {
  model_id: string;
  key: string;
  family: string;
  families: string[];
}

export interface ModelFamilies {
  aliases: FamilyAliasRow[];
  history: FamilyAliasRow[];
  preview: FamilyPreview | null;
}
