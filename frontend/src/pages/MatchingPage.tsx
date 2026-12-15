import { useMemo } from 'react';
import { Link as RouterLink } from 'react-router-dom';
import {
  Alert,
  Autocomplete,
  Box,
  Button,
  Chip,
  LinearProgress,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Typography,
} from '@mui/material';
import { EmptyState, ErrorAlert, MatchChip, PageHeader, Section } from '../components/common';
import { useWorkflow } from '../hooks/useWorkflow';
import type { MatchEntry, RosterDataEmployee } from '../types';

const IGNORE = '__ignore__';

export default function MatchingPage() {
  const { bothUploaded, analysis, matching, matchingLoading, analysisError, manualMatches, setManualMatch } = useWorkflow();

  const options = useMemo(() => matching?.rosterdata_employees ?? [], [matching]);
  const claimed = useMemo(() => {
    const s = new Set<string>();
    matching?.matches.forEach((m) => m.matched && s.add(m.matched.employee_key));
    return s;
  }, [matching]);

  if (!bothUploaded) {
    return (
      <>
        <PageHeader title="Employee Matching" />
        <EmptyState title="Nothing to match yet" text="Upload both workbooks to match roster employees with RosterData." to="/upload" action="Go to upload" />
      </>
    );
  }
  const s = matching?.summary;
  const open = s ? s.suggested + s.ambiguous + s.not_found : 0;

  return (
    <>
      <PageHeader
        title="Employee Matching"
        subtitle="Names are compared trimmed and case-insensitively. Anything that is not an exact, unique match needs your decision – it is never matched automatically."
        actions={<Button variant="contained" component={RouterLink} to="/preview" disabled={!matching || !s?.matched}>Next: preview</Button>}
      />
      {(matchingLoading || !matching) && !analysisError && <LinearProgress sx={{ mb: 2 }} />}
      <ErrorAlert message={analysisError} />
      {matching && s && (
        <>
          <Stack direction="row" gap={1} flexWrap="wrap" mb={2}>
            <Chip color="primary" label={`${s.total} roster employees`} />
            <Chip color="success" label={`${s.matched} matched`} />
            {s.suggested > 0 && <Chip color="warning" label={`${s.suggested} suggestion(s) to confirm`} />}
            {s.ambiguous > 0 && <Chip color="warning" label={`${s.ambiguous} ambiguous`} />}
            {s.not_found > 0 && <Chip color="error" label={`${s.not_found} not found`} />}
            {s.ignored > 0 && <Chip variant="outlined" label={`${s.ignored} ignored`} />}
          </Stack>
          {matching.blockers.map((b) => <Alert key={b} severity="error" sx={{ mb: 1 }}>{b}</Alert>)}
          {open > 0 && (
            <Alert severity="warning" sx={{ mb: 2 }}>
              {open} employee(s) are not matched. They will <b>not</b> be updated unless you confirm a match below.
            </Alert>
          )}

          <Section title="Roster employees" subtitle="Confirm a suggestion, pick the RosterData employee manually, or ignore the employee.">
            <TableContainer>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>Roster employee</TableCell>
                    <TableCell>Status</TableCell>
                    <TableCell>Matched RosterData employee</TableCell>
                    <TableCell sx={{ minWidth: 330 }}>Action</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {matching.matches.map((m) => (
                    <Row key={m.roster_key} m={m} options={options} claimed={claimed} manual={manualMatches[m.roster_key]} onSet={setManualMatch} />
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          </Section>

          <Section title="RosterData employees" subtitle={`${options.length} employees in the RosterData workbook – only matched ones can ever be changed.`}>
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.8 }}>
              {options.map((e) => (
                <Chip
                  key={e.employee_key}
                  size="small"
                  color={e.matched ? 'success' : 'default'}
                  variant={e.matched ? 'filled' : 'outlined'}
                  label={`${e.name}${e.employee_no ? ` · ${e.employee_no}` : ''}`}
                />
              ))}
            </Box>
          </Section>
        </>
      )}
      {!matching && analysis && !matchingLoading && <Typography color="text.secondary">No matching result yet.</Typography>}
    </>
  );
}

function Row({ m, options, claimed, manual, onSet }: {
  m: MatchEntry;
  options: RosterDataEmployee[];
  claimed: Set<string>;
  manual: string | undefined;
  onSet: (key: string, target: string | null) => void;
}) {
  const free = options.filter((o) => !claimed.has(o.employee_key) || o.employee_key === m.matched?.employee_key);
  return (
    <TableRow hover>
      <TableCell sx={{ fontWeight: 600 }}>{m.roster_name}</TableCell>
      <TableCell><MatchChip status={m.status} /></TableCell>
      <TableCell>
        {m.matched ? (
          <>
            {m.matched.name}
            <Typography variant="caption" color="text.secondary" display="block">
              {m.matched.employee_no ? `No ${m.matched.employee_no} · ` : ''}row{m.matched.rows.length === 1 ? '' : 's'} {m.matched.rows.join(', ')}
            </Typography>
          </>
        ) : (
          <Typography variant="body2" color="text.secondary">{m.message || '—'}</Typography>
        )}
      </TableCell>
      <TableCell>
        <Stack gap={1}>
          {(m.status === 'suggested' || m.status === 'ambiguous') &&
            m.candidates.slice(0, 4).map((c) => (
              <Stack key={c.employee_key} direction="row" gap={1} alignItems="center" flexWrap="wrap">
                <Button size="small" variant="outlined" color="success" onClick={() => onSet(m.roster_key, c.employee_key)}>
                  Confirm: {c.name}
                </Button>
                <Typography variant="caption" color="text.secondary">{Math.round(c.score * 100)}% · {c.reason}</Typography>
              </Stack>
            ))}
          {m.status !== 'matched' && (
            <Autocomplete
              size="small"
              options={free}
              getOptionLabel={(o) => `${o.name}${o.employee_no ? ` (${o.employee_no})` : ''}`}
              isOptionEqualToValue={(a, b) => a.employee_key === b.employee_key}
              onChange={(_, v) => v && onSet(m.roster_key, v.employee_key)}
              value={null}
              blurOnSelect
              renderInput={(p) => <TextField {...p} placeholder="Match manually…" inputProps={{ ...p.inputProps, 'aria-label': `match ${m.roster_name}` }} />}
            />
          )}
          <Stack direction="row" gap={1}>
            {m.status !== 'matched' && m.status !== 'ignored' && manual !== IGNORE && (
              <Button size="small" color="inherit" onClick={() => onSet(m.roster_key, IGNORE)}>Ignore employee</Button>
            )}
            {manual && (
              <Button size="small" color="inherit" onClick={() => onSet(m.roster_key, null)}>Undo my choice</Button>
            )}
          </Stack>
        </Stack>
      </TableCell>
    </TableRow>
  );
}
