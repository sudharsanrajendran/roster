/** Types mirroring the FastAPI responses. */

export type Level = 'error' | 'warning' | 'info';
export interface Issue {
  level: Level;
  message: string;
}

export type UploadKind = 'shift_roster' | 'roster_data';

export interface UploadedFile {
  file_id: string;
  kind: UploadKind;
  filename: string;
  size: number;
  extension: string;
  sheets: string[];
  warnings: string[];
  uploaded_at: string;
}

export interface FileRef {
  file_id: string;
  filename: string;
  size: number;
}

/** Per-sheet mapping of the NOC roster (all indexes are 1-based). */
export interface SheetMapping {
  header_row?: number | null;
  weekday_row?: number | null;
  name_col?: number | null;
  first_date_col?: number | null;
  last_date_col?: number | null;
  month?: number | null;
  year?: number | null;
}
export interface SheetOverride extends SheetMapping {
  include?: boolean;
}

export interface RosterSheet {
  sheet: string;
  state: string;
  detected: boolean;
  needs_mapping: boolean;
  include: boolean;
  confidence: number;
  mapping: SheetMapping;
  period: { start: string; end: string } | null;
  date_count: number;
  employee_count: number;
  employees: { name: string; row: number }[];
  codes_found: Record<string, number>;
  issues: Issue[];
  notes: string[];
}

export interface RosterRange {
  shift: string;
  start: string;
  end: string;
  weekly_off: string[];
  weekly_off_weekdays: number[];
  work_days: number;
  off_days: number;
  login: string | null;
  logout: string | null;
  mapped: boolean;
  next_day_logout: boolean;
  notes: string[];
}

export interface RosterEmployee {
  key: string;
  name: string;
  duplicate: boolean;
  sheets: string[];
  rows: Record<string, number>;
  period: { start: string; end: string } | null;
  day_count: number;
  ranges: RosterRange[];
  issues: Issue[];
  blockers: string[];
  uncovered: { date: string; code: string; kind: string }[];
}

export interface CodeInfo {
  code: string;
  count: number;
  type: string;
  login: string | null;
  logout: string | null;
  source?: string;
  next_day_logout?: boolean;
  /** present when several team rosters are processed together */
  team?: string;
}

export interface ColumnInfo {
  index: number;
  letter: string;
  header: string;
  confidence: number;
}

export interface RosterDataInfo {
  file: FileRef;
  sheet: string;
  header_row: number;
  first_data_row: number;
  last_data_row: number;
  columns: Record<string, ColumnInfo>;
  missing_columns: string[];
  required_missing: string[];
  needs_mapping: boolean;
  employee_count: number;
  row_count: number;
  issues: Issue[];
  writer: Record<string, { mode: string; format: string; source: string }>;
  insertion_blockers: string[];
  candidate_sheets: string[];
  headers: { index: number; letter: string; header: string }[];
}

export interface RosterDataOverride {
  sheet?: string;
  header_row?: number;
  columns?: Record<string, number>;
}

export interface Analysis {
  ready: boolean;
  blockers: string[];
  issues: Issue[];
  roster: {
    file: FileRef;
    sheets: RosterSheet[];
    employee_count: number;
    codes: CodeInfo[];
    employees: RosterEmployee[];
  };
  rosterdata: RosterDataInfo;
}

export type MatchStatus = 'matched' | 'manual' | 'saved' | 'suggested' | 'ambiguous' | 'not_found' | 'ignored';
export interface Candidate {
  employee_key: string;
  employee_no: string;
  name: string;
  score: number;
  reason: string;
  rows: number[];
}
export interface MatchedEmployee {
  employee_key: string;
  employee_no: string;
  name: string;
  rows: number[];
}
export interface MatchEntry {
  roster_key: string;
  roster_name: string;
  status: MatchStatus;
  matched: MatchedEmployee | null;
  candidates: Candidate[];
  message: string;
}
export interface RosterDataEmployee {
  employee_key: string;
  employee_no: string;
  name: string;
  rows: number[];
  matched: boolean;
}
export interface MatchResponse {
  ready: boolean;
  blockers: string[];
  matches: MatchEntry[];
  summary: { total: number; matched: number; saved?: number; suggested: number; ambiguous: number; not_found: number; ignored: number };
  rosterdata_employees: RosterDataEmployee[];
}

export type PlanState = 'ready' | 'insert' | 'blocked';
export interface PlanEmployee {
  roster_key: string;
  roster_name: string;
  employee_key: string;
  employee_no: string;
  employee_name: string;
  match_status: MatchStatus;
  status: PlanState;
  selected: boolean;
  existing_rows: number[];
  range_count: number;
  rows_to_insert: number;
  blockers: string[];
  warnings: string[];
  info: string[];
  period: { start: string; end: string } | null;
}
export interface PreviewRow {
  roster_key: string;
  employee_no: string;
  employee_name: string;
  roster_name: string;
  previous_shift: string;
  new_shift: string;
  login: string | null;
  logout: string | null;
  start_date: string;
  end_date: string;
  weekly_off: string[];
  next_day_logout: boolean;
  target_row: number | null;
  action: 'update' | 'insert';
  status: string;
  state: PlanState;
  selected: boolean;
  notes: string[];
}
export interface Plan {
  plan_hash: string;
  employees: PlanEmployee[];
  rows: PreviewRow[];
  skipped: { roster_key: string; roster_name: string; status: MatchStatus; reason: string }[];
  warnings: string[];
  summary: {
    roster_employees: number;
    matched: number;
    ready: number;
    selected: number;
    blocked: number;
    not_matched: number;
    rows_to_update: number;
    rows_to_insert: number;
    rosterdata_employees: number;
    validation_warnings: number;
  };
  allow_insertion: boolean;
  writes: string[];
}

export interface ValidationCheck {
  id: string;
  title: string;
  status: 'pass' | 'fail' | 'warn';
  details: string[];
}
export interface ValidationReport {
  passed: boolean;
  failed: number;
  warnings: number;
  checks: ValidationCheck[];
  stats: Record<string, number>;
}
export interface PreviewResponse {
  ready: boolean;
  blockers: string[];
  plan: Plan;
  dry_run_validation: ValidationReport | null;
  analysis_issues: Issue[];
}

export interface ProcessSummary {
  roster_employees: number;
  employees_matched: number;
  employees_updated: number;
  employees_skipped: number;
  total_records_processed: number;
  rows_updated: number;
  rows_inserted: number;
  validation_errors: number;
  validation_warnings: number;
}
/** One next-month shift roster, generated per uploaded team roster. */
export interface NextMonthFile {
  source_filename: string;
  file_id?: string;
  filename?: string;
  month?: string;
  employees?: number;
  rotated?: number;
  fixed?: number;
  offs_only?: number;
  rotation?: string;
  error?: string;
}

export interface ProcessResult {
  success: boolean;
  file_id: string | null;
  filename: string | null;
  summary: ProcessSummary;
  validation: ValidationReport;
  skipped: { roster_name: string; reason: string }[];
  updated: { employee_name: string; rows: number[] }[];
  message: string;
}

export interface HistoryItem {
  id: string;
  timestamp: string;
  roster_filename: string;
  rosterdata_filename: string;
  total_employees: number;
  employees_matched: number;
  employees_updated: number;
  employees_skipped?: number;
  status: string;
  output_file_id: string | null;
  output_filename?: string | null;
  output_available: boolean;
  rows_written?: number;
  validation_errors?: number;
  validation_warnings?: number;
  error?: string;
}
export interface HistoryResponse {
  items: HistoryItem[];
  stats: { runs: number; completed: number; failed: number; employees_updated: number; last: HistoryItem | null };
}

export type CodeType = 'shift' | 'weekly_off' | 'holiday' | 'leave' | 'special';
export interface ShiftCodeRow {
  code: string;
  type: CodeType;
  login: string | null;
  logout: string | null;
  description: string;
}

export interface SettingsResponse {
  editable: {
    upload_ttl_hours: number;
    output_retention_days: number;
    default_allow_row_insertion: boolean;
    auto_insert_rows: boolean;
    next_day_logout_rule: 'crosses_midnight' | 'codes';
    night_shift_codes: string[];
    next_day_logout_value: string;
  };
  readonly: {
    max_upload_mb: number;
    roster_extensions: string[];
    rosterdata_extensions: string[];
    night_shift_codes: string[];
    next_day_logout_rules: string[];
    rules: string[];
  };
}

export interface Health {
  status: string;
  app: string;
  version: string;
  uptime_seconds: number;
  storage_writable: boolean;
  xls_conversion: boolean;
}

export interface ApiErrorBody {
  error: string;
  message: string;
  details?: string[] | null;
}

/* ---------- one-click automation -------------------------------------------------------------- */
export type StepStatus = 'done' | 'warning' | 'error' | 'skipped' | 'pending';
export interface AutoStep {
  label: string;
  status: StepStatus;
  detail: string;
}
export interface DetectedSheet {
  sheet: string;
  team?: string | null;
  filename?: string | null;
  used: boolean;
  needs_mapping: boolean;
  month: number | null;
  year: number | null;
  period: { start: string; end: string } | null;
  period_source: string;
  name_column: string | null;
  name_header: string;
  id_column: string | null;
  date_columns: string | null;
  header_row: number | null;
  weekday_row: number | null;
  employees: number;
  legend_codes: string[];
  issues: Issue[];
}
export interface LegendConflict {
  code: string;
  saved_login: string;
  saved_logout: string;
  roster_login: string;
  roster_logout: string;
  team?: string;
}
export interface DetectedRosterFile {
  file_id: string;
  filename: string;
  team: string;
  employees: number;
  sheets_used: number;
}
export interface ReviewItem {
  roster_key: string;
  roster_name: string;
  status: MatchStatus;
  message: string;
  candidates: Candidate[];
}
export interface AutoRunResponse {
  ready: boolean;
  can_approve: boolean;
  blockers: string[];
  needs_mapping: boolean;
  allow_row_insertion: boolean;
  steps: AutoStep[];
  detection: {
    roster: { filename: string; sheets: DetectedSheet[]; files?: DetectedRosterFile[] };
    rosterdata: {
      filename: string;
      sheet: string;
      header_row: number;
      columns: Record<string, string>;
      missing_columns: string[];
      employees: number;
      needs_mapping: boolean;
      insertion_blockers: string[];
      issues: Issue[];
    };
    codes: CodeInfo[];
    legend_conflicts: LegendConflict[];
  };
  stats: {
    employees_detected: number;
    employees_matched: number;
    roster_files?: number;
    multi_team_employees?: number;
    employees_selected: number;
    employees_skipped: number;
    date_ranges: number;
    validation_errors: number;
    rows_to_update: number;
    rows_to_insert: number;
  };
  review: ReviewItem[];
  rosterdata_employees: { employee_key: string; employee_no: string; name: string }[];
  plan: Plan;
  dry_run_validation: ValidationReport | null;
  issues: Issue[];
}
export interface EmployeeMapping {
  id: string;
  roster_name: string;
  employee_no: string | null;
  employee_name: string;
  created: string;
  updated: string;
  uses: number;
  last_used?: string;
}
