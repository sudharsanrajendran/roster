import { useEffect, useState } from 'react';
import {
  Alert,
  Button,
  IconButton,
  MenuItem,
  Snackbar,
  Stack,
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
import AddIcon from '@mui/icons-material/Add';
import DeleteIcon from '@mui/icons-material/DeleteOutline';
import { ErrorAlert, PageHeader, Section } from '../components/common';
import { api, errorMessage } from '../services/api';
import type { ShiftCodeRow } from '../types';

const TYPE_LABELS: Record<string, string> = {
  shift: 'Working shift',
  weekly_off: 'Weekly off',
  holiday: 'Holiday',
  leave: 'Leave',
};

export default function ShiftMappingPage() {
  const [rows, setRows] = useState<ShiftCodeRow[]>([]);
  const [types, setTypes] = useState<string[]>(Object.keys(TYPE_LABELS));
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api
      .shiftMapping()
      .then((d) => {
        setRows(d.codes);
        if (d.types?.length) setTypes(d.types);
      })
      .catch((e) => setError(errorMessage(e)))
      .finally(() => setLoading(false));
  }, []);

  const update = (i: number, patch: Partial<ShiftCodeRow>) => {
    setRows((r) => r.map((x, n) => (n === i ? { ...x, ...patch } : x)));
    setDirty(true);
  };
  const codes = rows.map((r) => r.code.trim().toUpperCase());
  const duplicate = (i: number) => !!codes[i] && codes.indexOf(codes[i]) !== i;
  const missingTimes = (r: ShiftCodeRow) => r.type === 'shift' && (!r.login || !r.logout);
  const invalid = rows.some((r, i) => !r.code.trim() || duplicate(i));

  async function save() {
    setError(null);
    try {
      const res = await api.saveShiftMapping(
        rows.map((r) => ({
          ...r,
          code: r.code.trim().toUpperCase(),
          login: r.type === 'shift' ? r.login || null : null,
          logout: r.type === 'shift' ? r.logout || null : null,
        })),
      );
      setRows(res.codes);
      setDirty(false);
      setSaved(true);
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  return (
    <>
      <PageHeader
        title="Shift Mapping"
        subtitle="Shift code → login / logout time. These times are written to RosterData; no time is ever guessed – a shift code without times blocks the update of that employee."
        actions={<Button variant="contained" disabled={!dirty || invalid} onClick={save}>Save mapping</Button>}
      />
      <ErrorAlert message={error} />
      <Section
        title="Shift codes"
        subtitle="A logout earlier than the login means the shift ends on the next day (Next Day Logout = Y is then set for night shifts only)."
        actions={
          <Button startIcon={<AddIcon />} onClick={() => { setRows([...rows, { code: '', type: 'shift', login: null, logout: null, description: '' }]); setDirty(true); }}>
            Add code
          </Button>
        }
      >
        <TableContainer>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Shift code</TableCell><TableCell>Type</TableCell><TableCell>Login time</TableCell>
                <TableCell>Logout time</TableCell><TableCell>Description</TableCell><TableCell />
              </TableRow>
            </TableHead>
            <TableBody>
              {rows.map((r, i) => (
                <TableRow key={i}>
                  <TableCell sx={{ width: 130 }}>
                    <TextField
                      size="small"
                      value={r.code}
                      error={!r.code.trim() || duplicate(i)}
                      helperText={duplicate(i) ? 'duplicate' : undefined}
                      onChange={(e) => update(i, { code: e.target.value })}
                      inputProps={{ 'aria-label': `code ${i + 1}` }}
                    />
                  </TableCell>
                  <TableCell sx={{ width: 170 }}>
                    <TextField select size="small" fullWidth value={r.type} onChange={(e) => update(i, { type: e.target.value as ShiftCodeRow['type'] })}>
                      {types.map((t) => <MenuItem key={t} value={t}>{TYPE_LABELS[t] ?? t}</MenuItem>)}
                    </TextField>
                  </TableCell>
                  <TableCell sx={{ width: 150 }}>
                    <TextField
                      size="small" type="time" disabled={r.type !== 'shift'} value={r.login ?? ''}
                      error={missingTimes(r)} onChange={(e) => update(i, { login: e.target.value || null })}
                      inputProps={{ 'aria-label': `login ${r.code}` }}
                    />
                  </TableCell>
                  <TableCell sx={{ width: 150 }}>
                    <TextField
                      size="small" type="time" disabled={r.type !== 'shift'} value={r.logout ?? ''}
                      error={missingTimes(r)} onChange={(e) => update(i, { logout: e.target.value || null })}
                      inputProps={{ 'aria-label': `logout ${r.code}` }}
                    />
                  </TableCell>
                  <TableCell>
                    <TextField size="small" fullWidth value={r.description} onChange={(e) => update(i, { description: e.target.value })} />
                  </TableCell>
                  <TableCell align="right">
                    <Tooltip title="Remove code">
                      <IconButton aria-label={`remove ${r.code}`} onClick={() => { setRows(rows.filter((_, n) => n !== i)); setDirty(true); }}>
                        <DeleteIcon />
                      </IconButton>
                    </Tooltip>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
        {!loading && rows.length === 0 && <Typography color="text.secondary" mt={2}>No codes configured.</Typography>}
        {rows.some(missingTimes) && (
          <Stack mt={2}><Alert severity="warning">A working shift has no login/logout time. Employees using it cannot be updated until you add the times.</Alert></Stack>
        )}
      </Section>
      <Snackbar open={saved} autoHideDuration={3500} onClose={() => setSaved(false)} message="Shift mapping saved" />
    </>
  );
}
