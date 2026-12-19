// The re-run list (027 FR-027.24), mirroring backend/src/schemas/math_fixes.py.

export interface RerunAction {
  ui_path: string;
  mcp_tool: string;
  mcp_args: Record<string, unknown>;
}

export interface RerunItem {
  kind: string;
  id: string;
  title: string;
  fix_ids: string[];
  /** the method it was computed with; null when the artifact does not record it */
  computed_with: string | null;
  current: string;
  /** "Computed before ENH-018 fix <ids>. <consequence> Re-run: <action>." */
  label: string;
  action: RerunAction;
  created_at: string | null;
}

export interface RerunsOut {
  items: RerunItem[];
  counts_by_kind: Record<string, number>;
  total: number;
  page: number;
  limit: number;
}
