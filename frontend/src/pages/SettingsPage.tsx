import { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  IconButton,
  MenuItem,
  Snackbar,
  Stack,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Tooltip,
  Typography,
} from '@mui/material';
import Grid from '@mui/material/Grid2';
import EditIcon from '@mui/icons-material/EditOutlined';
import DeleteIcon from '@mui/icons-material/DeleteOutline';
import { ErrorAlert, PageHeader, Section } from '../components/common';
import { api, errorMessage } from '../services/api';
import { useWorkflow } from '../hooks/useWorkflow';
import { fmtDateTime } from '../services/format';
import type { EmployeeMapping, SettingsResponse } from '../types';

function SavedMatches({ onError, onMessage }: { onError: (m: string) => void; onMessage: (m: string) => void }) {
  const [items, setItems] = useState<EmployeeMapping[] | null>(null);
  const [filter, setFilter] = useState('');
  const [editing, setEditing] = useState<EmployeeMapping | null>(null);

  const load = useCallback(() => {
    api.employeeMappings().then(setItems).catch((e) => onError(errorMessage(e)));
  }, [onError]);
  useEffect(load, [load]);

  async function save() {
    if (!editing) return;
    try {
      await api.updateEmployeeMapping(editing.id, {
        roster_name: editing.roster_name,
        employee_no: editing.employee_no ?? '',
        employee_name: editing.employee_name,
      });
      setEditing(null);
      onMessage('Saved match updated');
      load();
    } catch (e) {
      onError(errorMessage(e));
    }
  }

  async function remove(m: EmployeeMapping) {
    if (!window.confirm(`Delete the saved match "${m.roster_name}" → ${m.employee_name}?`)) return;
    try {
      await api.deleteEmployeeMapping(m.id);
      onMessage('Saved match deleted');
      load();
    } catch (e) {
      onError(errorMessage(e));
    }
  }

  const shown = (items ?? []).filter((m) =>
    `${m.roster_name} ${m.employee_name} ${m.employee_no ?? ''}`.toLowerCase().includes(filter.toLowerCase()),
  );

  return (
    <Section
      title="Saved employee matches"
      subtitle="Matches you confirmed by hand. They are reused automatically for future rosters (only when that employee exists exactly once in the uploaded RosterData)."
      actions={<TextField size="small" placeholder="Search" value={filter} onChange={(e) => setFilter(e.target.value)} />}
    >
      {items && items.length === 0 ? (
        <Typography color="text.secondary">
          No saved matches yet. When you choose an employee in the review section of the main page, the match is saved here.
        </Typography>
      ) : (
        <TableContainer sx={{ maxHeight: 420 }}>
          <Table size="small" stickyHeader data-testid="saved-matches">
            <TableHead>
              <TableRow>
                <TableCell>Name in roster</TableCell>
                <TableCell>RosterData employee</TableCell>
                <TableCell>Employee ID</TableCell>
                <TableCell align="right">Used</TableCell>
                <TableCell>Last changed</TableCell>
                <TableCell align="right">Actions</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {shown.map((m) => (
                <TableRow key={m.id} hover>
                  <TableCell>{m.roster_name}</TableCell>
                  <TableCell>{m.employee_name}</TableCell>
                  <TableCell>{m.employee_no ?? '—'}</TableCell>
                  <TableCell align="right">{m.uses}</TableCell>
                  <TableCell>{fmtDateTime(m.updated)}</TableCell>
                  <TableCell align="right">
                    <Tooltip title="Edit"><IconButton size="small" onClick={() => setEditing({ ...m })}><EditIcon fontSize="small" /></IconButton></Tooltip>
                    <Tooltip title="Delete"><IconButton size="small" onClick={() => void remove(m)}><DeleteIcon fontSize="small" /></IconButton></Tooltip>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      )}
      <Dialog open={!!editing} onClose={() => setEditing(null)} fullWidth maxWidth="sm">
        <DialogTitle>Edit saved match</DialogTitle>
        {editing && (
          <DialogContent>
            <Stack gap={2} mt={1}>
              <TextField label="Name in roster" value={editing.roster_name} onChange={(e) => setEditing({ ...editing, roster_name: e.target.value })} />
              <TextField label="RosterData employee name" value={editing.employee_name} onChange={(e) => setEditing({ ...editing, employee_name: e.target.value })} />
              <TextField
                label="RosterData employee ID"
                value={editing.employee_no ?? ''}
                onChange={(e) => setEditing({ ...editing, employee_no: e.target.value })}
                helperText="Used to find the employee; leave empty to match on the exact name."
              />
            </Stack>
          </DialogContent>
        )}
        <DialogActions>
          <Button onClick={() => setEditing(null)}>Cancel</Button>
          <Button variant="contained" onClick={() => void save()}>Save</Button>
        </DialogActions>
      </Dialog>
    </Section>
  );
}

export default function SettingsPage() {
  const { setAllowInsertion } = useWorkflow();
  const [data, setData] = useState<SettingsResponse | null>(null);
  const [form, setForm] = useState<SettingsResponse['editable'] | null>(null);
  const [nightText, setNightText] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const load = () =>
    api
      .settings()
      .then((d) => {
        setData(d);
        setForm(d.editable);
        setNightText(d.editable.night_shift_codes.join(', '));
      })
      .catch((e) => setError(errorMessage(e)));
  useEffect(() => {
    void load();
  }, []);

  async function save() {
    if (!form) return;
    setError(null);
    try {
      const res = await api.saveSettings({
        ...form,
        night_shift_codes: nightText.split(',').map((s) => s.trim()).filter(Boolean),
      });
      setAllowInsertion(res.editable.default_allow_row_insertion);
      setMsg('Settings saved');
      await load();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  async function cleanup() {
    try {
      const r = await api.cleanup();
      setMsg(`Removed ${r.uploads ?? 0} expired upload(s) and ${r.outputs ?? 0} expired output file(s)`);
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  const onError = useCallback((m: string) => setError(m), []);
  const onMessage = useCallback((m: string) => setMsg(m), []);

  return (
    <>
      <PageHeader title="Settings" subtitle="Saved employee matches, business rules, retention and default behaviour." />
      <ErrorAlert message={error} />
      <Stack gap={3}>
        <SavedMatches onError={onError} onMessage={onMessage} />
        {form && data && (
          <Grid container spacing={3}>
            <Grid size={{ xs: 12, md: 6 }}>
              <Section title="Business rules" subtitle="Applied to every updated record when the template has these columns.">
                <Stack gap={2.5}>
                  <TextField
                    select
                    label="NextDayLogout is set when"
                    value={form.next_day_logout_rule}
                    onChange={(e) => setForm({ ...form, next_day_logout_rule: e.target.value as 'crosses_midnight' | 'codes' })}
                    helperText="Recommended: decide from the shift times, so it works for any company's shift codes."
                  >
                    <MenuItem value="crosses_midnight">the shift's logout time is on the next day (crosses midnight)</MenuItem>
                    <MenuItem value="codes">the shift code is one of the night shift codes below</MenuItem>
                  </TextField>
                  <TextField
                    label="Night shift codes"
                    value={nightText}
                    onChange={(e) => setNightText(e.target.value)}
                    disabled={form.next_day_logout_rule !== 'codes'}
                    helperText="Comma separated, e.g. 3S, N. Used only with the 'shift code' rule."
                  />
                  <TextField
                    label="NextDayLogout value"
                    value={form.next_day_logout_value}
                    onChange={(e) => setForm({ ...form, next_day_logout_value: e.target.value })}
                    helperText="Written for next-day shifts; every other shift is left blank."
                  />
                  <Alert severity="info" variant="outlined" sx={{ py: 0 }}>
                    Login No Show and Logout No Show are always left blank for updated records.
                  </Alert>
                </Stack>
              </Section>
            </Grid>
            <Grid size={{ xs: 12, md: 6 }}>
              <Section title="Storage & behaviour">
                <Stack gap={2.5}>
                  <FormControlLabel
                    control={<Switch checked={form.auto_insert_rows} onChange={(e) => setForm({ ...form, auto_insert_rows: e.target.checked })} />}
                    label="Analyze & Update: add the extra rows a shift change needs (only when the workbook passes the safety check; you still approve the preview)"
                  />
                  <FormControlLabel
                    control={<Switch checked={form.general_shift_unrostered} onChange={(e) => setForm({ ...form, general_shift_unrostered: e.target.checked })} />}
                    label="Employees in RosterData who are in none of the uploaded rosters get the general shift 2S (Saturday/Sunday off) for the roster period"
                  />
                  <FormControlLabel
                    control={<Switch checked={form.default_allow_row_insertion} onChange={(e) => setForm({ ...form, default_allow_row_insertion: e.target.checked })} />}
                    label="Step-by-step pages: allow inserting extra rows by default"
                  />
                  <TextField
                    type="number" label="Keep uploaded files for (hours)" value={form.upload_ttl_hours}
                    onChange={(e) => setForm({ ...form, upload_ttl_hours: Math.max(1, Number(e.target.value) || 1) })}
                    helperText="Uploads stay available until you refresh the page; on the server they are deleted after this time."
                  />
                  <TextField
                    type="number" label="Keep generated files and backups for (days)" value={form.output_retention_days}
                    onChange={(e) => setForm({ ...form, output_retention_days: Math.max(1, Number(e.target.value) || 1) })}
                  />
                </Stack>
              </Section>
            </Grid>
            <Grid size={12}>
              <Stack direction="row" gap={1.5}>
                <Button variant="contained" onClick={() => void save()}>Save settings</Button>
                <Button variant="outlined" onClick={() => void cleanup()}>Clean up expired files now</Button>
              </Stack>
            </Grid>
            <Grid size={12}>
              <Section title="Rules in effect">
                <Stack gap={1.2}>
                  {data.readonly.rules.map((r) => <Alert key={r} severity="info" variant="outlined" sx={{ py: 0 }}>{r}</Alert>)}
                </Stack>
                <Stack direction="row" gap={1} flexWrap="wrap" mt={2}>
                  <Chip variant="outlined" label={`Max upload ${data.readonly.max_upload_mb} MB`} />
                  <Chip variant="outlined" label={`Roster: ${data.readonly.roster_extensions.join(' ')}`} />
                  <Chip variant="outlined" label={`RosterData: ${data.readonly.rosterdata_extensions.join(' ')}`} />
                  <Chip variant="outlined" label="Processing is local – files are never sent to an external service" />
                </Stack>
              </Section>
            </Grid>
          </Grid>
        )}
      </Stack>
      <Snackbar open={!!msg} autoHideDuration={4000} onClose={() => setMsg(null)} message={msg ?? ''} />
    </>
  );
}
