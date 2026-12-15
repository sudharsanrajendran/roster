import { useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  MenuItem,
  TextField,
  Typography,
} from '@mui/material';
import { FIELD_LABELS, MONTHS, REQUIRED_FIELDS, colLetter } from '../services/format';
import type { RosterDataInfo, RosterDataOverride, RosterSheet, SheetOverride } from '../types';

/** "AF" -> 32, "3" -> 3, "" -> undefined */
export function parseColumn(text: string): number | undefined {
  const t = text.trim().toUpperCase();
  if (!t) return undefined;
  if (/^\d+$/.test(t)) return parseInt(t, 10);
  if (/^[A-Z]{1,3}$/.test(t)) return [...t].reduce((n, ch) => n * 26 + ch.charCodeAt(0) - 64, 0);
  return undefined;
}

export function RosterMappingDialog({ sheet, open, onClose, onSave }: {
  sheet: RosterSheet | null;
  open: boolean;
  onClose: () => void;
  onSave: (ov: SheetOverride) => void;
}) {
  const [f, setF] = useState({ include: true, header: '', name: '', first: '', last: '', month: '', year: '' });
  useEffect(() => {
    if (!sheet) return;
    const m = sheet.mapping;
    setF({
      include: true,
      header: m.header_row ? String(m.header_row) : '',
      name: m.name_col ? colLetter(m.name_col) : '',
      first: m.first_date_col ? colLetter(m.first_date_col) : '',
      last: m.last_date_col ? colLetter(m.last_date_col) : '',
      month: m.month ? String(m.month) : '',
      year: m.year ? String(m.year) : '',
    });
  }, [sheet, open]);
  if (!sheet) return null;

  const header = parseInt(f.header, 10);
  const name = parseColumn(f.name);
  const first = parseColumn(f.first);
  const last = parseColumn(f.last);
  const year = parseInt(f.year, 10);
  const month = parseInt(f.month, 10);
  const valid = header > 0 && name && first && last && last >= first && month >= 1 && month <= 12 && year >= 2000 && year <= 2100;

  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle>Map roster columns – “{sheet.sheet}”</DialogTitle>
      <DialogContent>
        <Alert severity="info" sx={{ mb: 2 }}>
          Enter what you see in Excel: row numbers as numbers, columns as letters (A, B … AF). The date header row holds
          day numbers 1–31 (or real dates); the name column holds the employee names.
        </Alert>
        <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 2 }}>
          <TextField label="Date header row" value={f.header} onChange={(e) => setF({ ...f, header: e.target.value })}
            inputProps={{ 'aria-label': 'header row' }} />
          <TextField label="Employee name column" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })}
            inputProps={{ 'aria-label': 'name column' }} />
          <TextField label="First date column" value={f.first} onChange={(e) => setF({ ...f, first: e.target.value })} />
          <TextField label="Last date column" value={f.last} onChange={(e) => setF({ ...f, last: e.target.value })} />
          <TextField select label="Month" value={f.month} onChange={(e) => setF({ ...f, month: e.target.value })}>
            {MONTHS.map((m, i) => <MenuItem key={m} value={String(i + 1)}>{m}</MenuItem>)}
          </TextField>
          <TextField label="Year" value={f.year} onChange={(e) => setF({ ...f, year: e.target.value })} />
        </Box>
        <FormControlLabel sx={{ mt: 1 }} control={<Checkbox checked={f.include} onChange={(e) => setF({ ...f, include: e.target.checked })} />}
          label="Use this worksheet" />
        {!valid && <Typography variant="caption" color="error">Please complete all fields with valid values.</Typography>}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button
          variant="contained"
          disabled={!valid}
          onClick={() => onSave({ include: f.include, header_row: header, name_col: name, first_date_col: first, last_date_col: last, month, year })}
        >
          Save mapping
        </Button>
      </DialogActions>
    </Dialog>
  );
}

export function RosterDataMappingDialog({ info, open, onClose, onSave }: {
  info: RosterDataInfo | null;
  open: boolean;
  onClose: () => void;
  onSave: (ov: RosterDataOverride) => void;
}) {
  const [sheet, setSheet] = useState('');
  const [headerRow, setHeaderRow] = useState('');
  const [cols, setCols] = useState<Record<string, string>>({});
  useEffect(() => {
    if (!info) return;
    setSheet(info.sheet || info.candidate_sheets[0] || '');
    setHeaderRow(info.header_row ? String(info.header_row) : '1');
    setCols(Object.fromEntries(Object.entries(info.columns).map(([k, v]) => [k, v.letter])));
  }, [info, open]);

  const options = useMemo(() => {
    const byLetter = new Map((info?.headers ?? []).map((h) => [h.letter, h.header]));
    const count = Math.max(26, info?.headers.length ?? 0);
    return Array.from({ length: count }, (_, i) => {
      const L = colLetter(i + 1);
      return { letter: L, label: byLetter.get(L) ? `${L} · ${byLetter.get(L)}` : L };
    });
  }, [info]);

  if (!info) return null;
  const hr = parseInt(headerRow, 10);
  const missing = REQUIRED_FIELDS.filter((f) => !cols[f]);
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle>Map RosterData columns</DialogTitle>
      <DialogContent>
        <Alert severity="info" sx={{ mb: 2 }}>
          The application normally finds these columns by their headers. Choose them here if your template uses
          different names. Required columns are marked *.
        </Alert>
        <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 2 }}>
          <TextField select label="Worksheet" value={sheet} onChange={(e) => setSheet(e.target.value)}>
            {info.candidate_sheets.map((s) => <MenuItem key={s} value={s}>{s}</MenuItem>)}
          </TextField>
          <TextField label="Header row" value={headerRow} onChange={(e) => setHeaderRow(e.target.value)} />
          {Object.keys(FIELD_LABELS).map((f) => (
            <TextField
              key={f}
              select
              size="small"
              label={FIELD_LABELS[f] + (REQUIRED_FIELDS.includes(f) ? ' *' : '')}
              value={cols[f] ?? ''}
              onChange={(e) => setCols({ ...cols, [f]: e.target.value })}
            >
              <MenuItem value=""><em>not mapped</em></MenuItem>
              {options.map((o) => <MenuItem key={o.letter} value={o.letter}>{o.label}</MenuItem>)}
            </TextField>
          ))}
        </Box>
        {missing.length > 0 && <Typography variant="caption" color="error">Map: {missing.map((m) => FIELD_LABELS[m]).join(', ')}</Typography>}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button
          variant="contained"
          disabled={!sheet || !(hr > 0) || missing.length > 0}
          onClick={() =>
            onSave({
              sheet,
              header_row: hr,
              columns: Object.fromEntries(
                Object.entries(cols).filter(([, v]) => v).map(([k, v]) => [k, parseColumn(v) as number]),
              ),
            })
          }
        >
          Save mapping
        </Button>
      </DialogActions>
    </Dialog>
  );
}
