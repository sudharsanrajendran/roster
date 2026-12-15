import { useEffect, useState } from 'react';
import { Link as RouterLink, useNavigate } from 'react-router-dom';
import {
  Accordion,
  AccordionDetails,
  AccordionSummary,
  Alert,
  AlertTitle,
  Box,
  Button,
  Checkbox,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  FormControlLabel,
  LinearProgress,
  Stack,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
} from '@mui/material';
import Grid from '@mui/material/Grid2';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
import DownloadIcon from '@mui/icons-material/DownloadOutlined';
import { EmptyState, ErrorAlert, IssueList, PageHeader, PlanChip, Section, ShiftChip, StatCard } from '../components/common';
import { useWorkflow } from '../hooks/useWorkflow';
import { api, errorMessage } from '../services/api';
import { fmtDate } from '../services/format';
import type { ProcessResult, ValidationReport } from '../types';
import PeopleIcon from '@mui/icons-material/PeopleAltOutlined';
import EditIcon from '@mui/icons-material/EditNoteOutlined';
import SkipIcon from '@mui/icons-material/SkipNextOutlined';
import RuleIcon from '@mui/icons-material/RuleOutlined';

export default function PreviewPage() {
  const w = useWorkflow();
  const navigate = useNavigate();
  const [confirm, setConfirm] = useState(false);
  const { preview, previewing, previewError, result } = w;

  // (re)build the preview whenever the page is opened with both files and an analysis available
  useEffect(() => {
    if (w.bothUploaded && w.analysis && !w.result) w.refreshPreview();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [w.bothUploaded, w.analysis]);

  if (result) return <ResultView result={result} onNew={() => { w.clearResult(); navigate('/upload'); }} />;

  if (!w.bothUploaded) {
    return (
      <>
        <PageHeader title="Preview & Update" />
        <EmptyState title="Nothing to preview yet" text="Upload both workbooks and review the matching first." to="/upload" action="Go to upload" />
      </>
    );
  }

  const plan = preview?.plan;
  const dry = preview?.dry_run_validation ?? null;
  // checkbox state is optimistic: it follows the user's choice at once, the plan is re-validated in the background
  const isSelected = (e: { roster_key: string; status: string; selected: boolean }) =>
    e.status !== 'blocked' && (w.selectedKeys ? w.selectedKeys.includes(e.roster_key) : e.selected);
  const selectedCount = plan?.employees.filter(isSelected).length ?? 0;
  const selectable = plan?.employees.filter((e) => e.status !== 'blocked').length ?? 0;
  const canApprove = !!preview && preview.ready && selectedCount > 0 && (!dry || dry.passed) && !previewing && !w.processing;

  function toggle(key: string, on: boolean) {
    if (!plan) return;
    const cur = new Set(plan.employees.filter(isSelected).map((e) => e.roster_key));
    if (on) cur.add(key);
    else cur.delete(key);
    w.setSelectedKeys([...cur]);
  }

  return (
    <>
      <PageHeader
        title="Preview & Update"
        subtitle="Review exactly what will change. Nothing is written until you approve."
        actions={
          <>
            <Button color="inherit" onClick={() => { w.setSelectedKeys(null); navigate('/matching'); }}>Cancel</Button>
            <Button variant="contained" size="large" disabled={!canApprove} onClick={() => setConfirm(true)}>
              Approve &amp; Update
            </Button>
          </>
        }
      />
      {previewing && <LinearProgress sx={{ mb: 2 }} />}
      <ErrorAlert message={previewError} title="Preview failed" />
      <ErrorAlert message={w.processError} title="Update failed" />
      {preview?.blockers.map((b) => <Alert key={b} severity="error" sx={{ mb: 1 }}>{b}</Alert>)}

      {!preview && previewing && <Stack alignItems="center" py={6}><CircularProgress /></Stack>}

      {plan && preview && (
        <>
          <Grid container spacing={2} mb={3}>
            <Grid size={{ xs: 6, md: 3 }}><StatCard title="Roster employees" value={plan.summary.roster_employees} icon={<PeopleIcon />} /></Grid>
            <Grid size={{ xs: 6, md: 3 }}><StatCard title="Selected for update" value={selectedCount} icon={<EditIcon />} color="success" /></Grid>
            <Grid size={{ xs: 6, md: 3 }}><StatCard title="Rows to update / insert" value={`${plan.summary.rows_to_update} / ${plan.summary.rows_to_insert}`} icon={<RuleIcon />} color="info" /></Grid>
            <Grid size={{ xs: 6, md: 3 }}><StatCard title="Skipped / needs review" value={plan.skipped.length + plan.summary.blocked} icon={<SkipIcon />} color="warning" /></Grid>
          </Grid>

          <Section title="Row insertion" subtitle="Employees whose roster needs more date ranges than they have RosterData rows need extra rows.">
            <FormControlLabel
              control={<Switch checked={w.allowInsertion} onChange={(e) => w.setAllowInsertion(e.target.checked)} />}
              label="Allow inserting extra rows directly below an employee’s existing rows"
            />
            <Typography variant="caption" color="text.secondary" display="block">
              The workbook structure changes only when you enable this. New rows copy the style of the employee’s existing row; the other employees are untouched.
            </Typography>
            {w.allowInsertion && plan.summary.rows_to_insert > 0 && (
              <Alert severity="info" sx={{ mt: 1 }}>{plan.summary.rows_to_insert} row(s) will be inserted.</Alert>
            )}
          </Section>

          <Section title="Employees" subtitle="Select or deselect the employees to update.">
            <TableContainer>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell padding="checkbox">
                      <Checkbox
                        inputProps={{ 'aria-label': 'select all' }}
                        checked={selectedCount > 0 && selectedCount === selectable}
                        indeterminate={selectedCount > 0 && selectedCount < selectable}
                        onChange={(_, on) => w.setSelectedKeys(on ? plan.employees.filter((e) => e.status !== 'blocked').map((e) => e.roster_key) : [])}
                      />
                    </TableCell>
                    <TableCell>Roster employee</TableCell><TableCell>RosterData employee</TableCell>
                    <TableCell align="right">Existing rows</TableCell><TableCell align="right">Ranges</TableCell><TableCell>Status</TableCell><TableCell>Notes</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {plan.employees.map((e) => (
                    <TableRow key={e.roster_key} hover selected={isSelected(e)}>
                      <TableCell padding="checkbox">
                        <Checkbox
                          disabled={e.status === 'blocked'}
                          checked={isSelected(e)}
                          onChange={(_, on) => toggle(e.roster_key, on)}
                          inputProps={{ 'aria-label': `select ${e.roster_name}` }}
                        />
                      </TableCell>
                      <TableCell sx={{ fontWeight: 600 }}>{e.roster_name}</TableCell>
                      <TableCell>{e.employee_name}{e.employee_no ? ` (${e.employee_no})` : ''}</TableCell>
                      <TableCell align="right">{e.existing_rows.length}</TableCell>
                      <TableCell align="right">{e.range_count}</TableCell>
                      <TableCell><PlanChip state={e.status} /></TableCell>
                      <TableCell sx={{ maxWidth: 420 }}>
                        {e.blockers.map((b) => <Typography key={b} variant="caption" color="error" display="block">{b}</Typography>)}
                        {e.warnings.map((b) => <Typography key={b} variant="caption" color="warning.main" display="block">{b}</Typography>)}
                        {e.info.map((b) => <Typography key={b} variant="caption" color="text.secondary" display="block">{b}</Typography>)}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
            {plan.skipped.length > 0 && (
              <Box mt={2}>
                <Typography variant="subtitle2" gutterBottom>Not updated</Typography>
                {plan.skipped.map((s) => (
                  <Typography key={s.roster_key} variant="body2" color="text.secondary">• <b>{s.roster_name}</b> – {s.reason}</Typography>
                ))}
              </Box>
            )}
          </Section>

          <Section title="Changes to be written" subtitle="Login/Logout No Show stay blank; Next Day Logout is Y for 3S only.">
            <TableContainer>
              <Table size="small" data-testid="preview-table" sx={{ '& td, & th': { px: 1, whiteSpace: 'nowrap' } }}>
                <TableHead>
                  <TableRow>
                    <TableCell>Employee Name</TableCell><TableCell>Previous Shift</TableCell><TableCell>New Shift</TableCell>
                    <TableCell>Start Date</TableCell><TableCell>End Date</TableCell><TableCell>Weekly Off</TableCell>
                    <TableCell>Login–Logout</TableCell><TableCell>Next Day Logout</TableCell><TableCell>Row</TableCell><TableCell>Update Status</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {plan.rows.map((r, i) => (
                    <TableRow key={i} sx={{ opacity: r.selected || r.state === 'blocked' ? 1 : 0.45 }}>
                      <TableCell sx={{ fontWeight: 600 }}>{r.employee_name}</TableCell>
                      <TableCell>{r.previous_shift}</TableCell>
                      <TableCell>{r.new_shift ? <ShiftChip code={r.new_shift} /> : '—'}</TableCell>
                      <TableCell>{fmtDate(r.start_date)}</TableCell>
                      <TableCell>{fmtDate(r.end_date)}</TableCell>
                      <TableCell>{r.weekly_off.join(', ') || '—'}</TableCell>
                      <TableCell>{r.login ? `${r.login}–${r.logout}` : <Chip size="small" color="error" label="no mapping" />}</TableCell>
                      <TableCell>{r.next_day_logout ? 'Y' : ''}</TableCell>
                      <TableCell>{r.target_row ? r.target_row : 'new'}</TableCell>
                      <TableCell>
                        <Chip
                          size="small"
                          color={r.state === 'blocked' ? 'error' : r.state === 'insert' ? 'info' : 'success'}
                          label={r.state === 'blocked' ? 'Needs review' : r.state === 'insert' ? 'Insert row' : 'Update row'}
                          title={r.status}
                        />
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          </Section>

          {(plan.warnings.length > 0 || preview.analysis_issues.length > 0) && (
            <Section title="Validation warnings">
              {plan.warnings.map((x) => <Alert key={x} severity="warning" variant="outlined" sx={{ mb: 1 }}>{x}</Alert>)}
              <IssueList issues={preview.analysis_issues} />
            </Section>
          )}

          {dry && (
            <Section
              title="Pre-update validation (dry run)"
              subtitle="The update was generated in memory and compared with your original workbook – nothing has been saved."
              actions={<Chip color={dry.passed ? 'success' : 'error'} label={dry.passed ? 'All checks passed' : `${dry.failed} check(s) failed`} />}
            >
              <Checks report={dry} />
            </Section>
          )}

          <Stack direction="row" gap={1.5} justifyContent="flex-end" mb={4}>
            <Button color="inherit" onClick={() => navigate('/matching')}>Cancel</Button>
            <Button variant="contained" size="large" disabled={!canApprove} onClick={() => setConfirm(true)}>
              Approve &amp; Update
            </Button>
          </Stack>
        </>
      )}

      {!plan && !previewing && !previewError && (
        <Typography color="text.secondary">
          No preview available. <Button component={RouterLink} to="/analysis">Check the analysis</Button>
        </Typography>
      )}

      <Dialog open={confirm} onClose={() => !w.processing && setConfirm(false)}>
        <DialogTitle>Approve and update RosterData?</DialogTitle>
        <DialogContent>
          <DialogContentText>
            {selectedCount} employee(s) will be written to a <b>new</b> copy of the RosterData workbook
            ({plan?.summary.rows_to_update ?? 0} row(s) updated, {plan?.summary.rows_to_insert ?? 0} inserted). The uploaded original
            is kept untouched and a backup is stored. Rows of every other employee stay unchanged.
          </DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setConfirm(false)} disabled={w.processing}>Back</Button>
          <Button
            variant="contained"
            disabled={w.processing}
            startIcon={w.processing ? <CircularProgress size={16} color="inherit" /> : undefined}
            onClick={async () => { await w.approve(); setConfirm(false); }}
          >
            {w.processing ? 'Updating…' : 'Yes, update'}
          </Button>
        </DialogActions>
      </Dialog>
    </>
  );
}

function Checks({ report }: { report: ValidationReport }) {
  return (
    <Box>
      {report.checks.map((c) => (
        <Accordion key={c.id} disableGutters variant="outlined" defaultExpanded={c.status !== 'pass'} sx={{ mb: 0.8 }}>
          <AccordionSummary expandIcon={<ExpandMoreIcon />}>
            <Stack direction="row" gap={1.5} alignItems="center">
              <Chip size="small" color={c.status === 'pass' ? 'success' : c.status === 'warn' ? 'warning' : 'error'} label={c.status.toUpperCase()} />
              <Typography fontWeight={600}>{c.title}</Typography>
            </Stack>
          </AccordionSummary>
          <AccordionDetails>
            {c.details.length ? c.details.map((d, i) => <Typography key={i} variant="body2" color="text.secondary">• {d}</Typography>) : <Typography variant="body2" color="text.secondary">No differences found.</Typography>}
          </AccordionDetails>
        </Accordion>
      ))}
    </Box>
  );
}

function ResultView({ result, onNew }: { result: ProcessResult; onNew: () => void }) {
  const [err, setErr] = useState<string | null>(null);
  const s = result.summary;
  return (
    <>
      <PageHeader
        title={result.success ? 'Update completed' : 'Update was not completed'}
        actions={<Button variant="outlined" onClick={onNew}>Start a new update</Button>}
      />
      <Alert severity={result.success ? 'success' : 'error'} sx={{ mb: 3 }}>
        <AlertTitle>{result.success ? 'The updated RosterData workbook is ready' : 'No workbook was produced'}</AlertTitle>
        {result.message}
        {result.success && result.file_id && (
          <Box mt={1.5}>
            <Button
              variant="contained"
              startIcon={<DownloadIcon />}
              onClick={() => api.download(result.file_id!, result.filename ?? 'RosterData_Updated.xlsx').catch((e) => setErr(errorMessage(e)))}
            >
              Download updated Excel
            </Button>
          </Box>
        )}
      </Alert>
      <ErrorAlert message={err} />

      <Grid container spacing={2} mb={3}>
        <Grid size={{ xs: 6, md: 3 }}><StatCard title="Records processed" value={s.total_records_processed} icon={<RuleIcon />} /></Grid>
        <Grid size={{ xs: 6, md: 3 }}><StatCard title="Employees updated" value={s.employees_updated} icon={<EditIcon />} color="success" /></Grid>
        <Grid size={{ xs: 6, md: 3 }}><StatCard title="Employees skipped" value={s.employees_skipped} icon={<SkipIcon />} color="warning" /></Grid>
        <Grid size={{ xs: 6, md: 3 }}><StatCard title="Validation errors" value={s.validation_errors} icon={<RuleIcon />} color={s.validation_errors ? 'error' : 'success'} caption={`${s.validation_warnings} warning(s)`} /></Grid>
      </Grid>

      {result.updated.length > 0 && (
        <Section title="Updated employees" subtitle={`${s.rows_updated} row(s) updated, ${s.rows_inserted} row(s) inserted`}>
          {result.updated.map((u) => (
            <Typography key={u.employee_name} variant="body2">• <b>{u.employee_name}</b> – rows {u.rows.join(', ')}</Typography>
          ))}
        </Section>
      )}
      {result.skipped.length > 0 && (
        <Section title="Not updated">
          {result.skipped.map((u) => <Typography key={u.roster_name} variant="body2" color="text.secondary">• <b>{u.roster_name}</b> – {u.reason}</Typography>)}
        </Section>
      )}
      <Section title="Formatting & integrity validation" subtitle="Original workbook compared with the updated workbook">
        <Checks report={result.validation} />
      </Section>
    </>
  );
}
