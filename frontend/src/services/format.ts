export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

/** 2027-01-31 -> 31/01/2027 (the format used in RosterData). */
export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  return m ? `${m[3]}/${m[2]}/${m[1]}` : iso;
}

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

export function fmtRange(start: string, end: string): string {
  return `${fmtDate(start)} – ${fmtDate(end)}`;
}

export const MONTHS = [
  'January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December',
];

export function colLetter(idx: number | null | undefined): string {
  if (!idx) return '';
  let n = idx;
  let s = '';
  while (n > 0) {
    const r = (n - 1) % 26;
    s = String.fromCharCode(65 + r) + s;
    n = Math.floor((n - 1) / 26);
  }
  return s;
}

export const FIELD_LABELS: Record<string, string> = {
  employee_no: 'Employee No',
  employee_name: 'Employee Name',
  from_date: 'From Date',
  to_date: 'To Date',
  login_office: 'Login Office Location',
  logout_office: 'Logout Office Location',
  login_time: 'Login Time',
  logout_time: 'Logout Time',
  login_noshow: 'Login No Show',
  logout_noshow: 'Logout No Show',
  next_day_logout: 'Next Day Logout',
  weekly_off1: 'Weekly Off 1',
  weekly_off2: 'Weekly Off 2',
  weekly_off3: 'Weekly Off 3',
};

export const REQUIRED_FIELDS = ['employee_name', 'from_date', 'to_date'];
