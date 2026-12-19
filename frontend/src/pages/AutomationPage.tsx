import { useEffect, useMemo, useRef, useState } from 'react';
import { Link as RouterLink } from 'react-router-dom';
import {
  Accordion,
  AccordionDetails,
  AccordionSummary,
  Alert,
  AlertTitle,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  LinearProgress,
  MenuItem,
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
import Grid from '@mui/material/Grid2';
import PlayArrowIcon from '@mui/icons-material/PlayCircleFilledWhiteOutlined';
import DownloadIcon from '@mui/icons-material/Download';
import NextMonthIcon from '@mui/icons-material/EventRepeat';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
import CheckIcon from '@mui/icons-material/CheckCircle';
import WarnIcon from '@mui/icons-material/WarningAmber';
import ErrorIcon from '@mui/icons-material/Error';
import PendingIcon from '@mui/icons-material/HourglassEmpty';
import SkipIcon from '@mui/icons-material/RemoveCircleOutline';
import FileDropzone from '../components/FileDropzone';
import { ErrorAlert, ShiftChip } from '../components/common';
import { useWorkflow } from '../hooks/useWorkflow';
import { usePageMemory } from '../hooks/usePageMemory';
import { api, errorMessage, errorStatus } from '../services/api';
import { fmtDate } from '../services/format';
import type { AutoRunResponse, AutoStep, NextMonthFile, ProcessResult, ReviewItem, StepStatus } from '../types';

const IGNORE = '__ignore__';
// "Create next month shift roster" is switched off for now (the backend route is commented out too).
const NEXT_MONTH_ENABLED = false;

const STEP_LABELS = [
  'Read both workbooks',
  'Identify workbook structure',
  'Detect month and year',
  'Detect employee name columns',
  'Detect date columns',
  'Identify shift codes',
  'Match employees',
  'Reuse saved approved mappings',
  'Identify date ranges',
  'Validate shift details',
  'Generate update preview',
  'Validate the changes',
  'Update RosterData into a separate output file',
  'Generate the final downloadable workbook',
];
const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

type Phase = 'idle' | 'running' | 'review' | 'approval' | 'blocked' | 'generating' | 'done' | 'failed' | 'cancelled';
const PHASE_LABEL: Record<Phase, string> = {
  idle: 'Waiting for files',
  running: 'Analysing…',
  review: 'Needs your review',
  approval: 'Awaiting approval',
  blocked: 'Action required',
  generating: 'Generating Excel…',
  done: 'Completed',
  failed: 'Failed',
  cancelled: 'Cancelled',
};

function StepIcon({ status }: { status: StepStatus }) {
  if (status === 'done') return <CheckIcon color="success" fontSize="small" />;
  if (status === 'warning') return <WarnIcon color="warning" fontSize="small" />;
  if (status === 'error') return <ErrorIcon color="error" fontSize="small" />;
  if (status === 'pending') return <PendingIcon color="info" fontSize="small" />;
  return <SkipIcon color="disabled" fontSize="small" />;
}

function Metric({ label, value, color, testId }: { label: string; value: string | number; color?: string; testId?: string }) {
  return (
    <Card variant="outlined" sx={{ height: '100%' }}>
      <CardContent sx={{ py: 1.5, '&:last-child': { pb: 1.5 } }}>
        <Typography variant="caption" color="text.secondary" textTransform="uppercase" letterSpacing={0.4}>
          {label}
        </Typography>
        <Typography variant="h5" fontWeight={700} color={color} data-testid={testId}>
          {value}
        </Typography>
      </CardContent>
    </Card>
  );
}

export default function AutomationPage() {
  const w = useWorkflow();
  // kept while the user visits other menus (until the page is refreshed)
  const [run, setRun] = usePageMemory<AutoRunResponse | null>('auto.run', null);
  const [phase, setPhase] = usePageMemory<Phase>('auto.phase', 'idle');
  const [error, setError] = usePageMemory<string | null>('auto.error', null);
  const [tick, setTick] = useState(0);
  const [ignored, setIgnored] = usePageMemory<Record<string, string>>('auto.ignored', {});
  const [choice, setChoice] = usePageMemory<Record<string, string>>('auto.choice', {});
  const [result, setResult] = usePageMemory<ProcessResult | null>('auto.result', null);
  const [nextMonth, setNextMonth] = usePageMemory<NextMonthFile[] | null>('auto.nextMonth', null);
  const [nextBusy, setNextBusy] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [notice, setNotice] = usePageMemory<string | null>('auto.notice', null);
  const [filesKey, setFilesKey] = usePageMemory<string | null>('auto.files', null);
  const timer = useRef<number | null>(null);

  const canStart = w.bothUploaded && phase !== 'running' && phase !== 'generating';

  // reset the run when the user replaces or removes a file (not when coming back from another menu)
  const currentFiles = [w.roster?.file_id, w.rosterData?.file_id, ...w.extraRosters.map((f) => f.file_id)].join(',');
  useEffect(() => {
    if (filesKey === currentFiles) return;
    setFilesKey(currentFiles);
    if (filesKey === null) return;     // first visit in this browser session: nothing to reset
    setRun(null);
    setIgnored({});
    setChoice({});
    setResult(null);
    setNextMonth(null);
    setError(null);
    setNotice(null);
    setPhase('idle');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentFiles]);

  useEffect(() => () => {
    if (timer.current) window.clearInterval(timer.current);
  }, []);

  async function createNextMonth() {
    if (!w.roster) return;
    setNextBusy(true);
    try {
      const ids = [w.roster.file_id, ...w.extraRosters.map((f) => f.file_id)];
      setNextMonth((await api.nextMonthRoster(ids)).files);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setNextBusy(false);
    }
  }

  function body(manual: Record<string, string> = ignored) {
    return {
      roster_file_id: w.roster!.file_id,
      roster_data_file_id: w.rosterData!.file_id,
      roster_file_ids: w.extraRosters.length ? [w.roster!.file_id, ...w.extraRosters.map((f) => f.file_id)] : undefined,
      roster_mapping: Object.keys(w.rosterOverrides).length ? w.rosterOverrides : undefined,
      rosterdata_mapping: w.rosterDataOverride,
      manual_matches: manual,
    };
  }

  async function analyze(manual: Record<string, string> = ignored) {
    if (!w.roster || !w.rosterData) return;
    setError(null);
    setNotice(null);
    setResult(null);
    setNextMonth(null);
    setPhase('running');
    setTick(0);
    if (timer.current) window.clearInterval(timer.current);
    timer.current = window.setInterval(() => setTick((t) => Math.min(t + 1, 11)), 350);
    try {
      const r = await api.autoRun(body(manual));
      setRun(r);
      setPhase(r.needs_mapping || !r.ready ? 'blocked' : r.can_approve ? (r.review.length ? 'review' : 'approval') : r.review.length ? 'review' : 'blocked');
    } catch (e) {
      setRun(null);
      setPhase('failed');
      if (errorStatus(e) === 404) {
        w.clearRosters();
        w.setFile('roster_data', null);
        setError('The uploaded files expired on the server. Please upload them again.');
      } else setError(errorMessage(e));
    } finally {
      if (timer.current) window.clearInterval(timer.current);
      timer.current = null;
    }
  }

  async function confirmMatch(item: ReviewItem) {
    const key = choice[item.roster_key];
    const target = run?.rosterdata_employees.find((e) => e.employee_key === key);
    if (!target) return;
    try {
      await api.saveEmployeeMapping({ roster_name: item.roster_name, employee_no: target.employee_no || null, employee_name: target.name });
      setNotice(`Saved: "${item.roster_name}" → ${target.name}. This match will be reused automatically next time.`);
      // applied to this run directly as well (names found in several team rosters are always confirmed per run)
      const next = { ...ignored, [item.roster_key]: key };
      setIgnored(next);
      await analyze(next);
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  async function skip(item: ReviewItem) {
    const next = { ...ignored, [item.roster_key]: IGNORE };
    setIgnored(next);
    await analyze(next);
  }

  async function adoptRosterTimes() {
    if (!run) return;
    try {
      const { codes } = await api.shiftMapping();
      const byCode = new Map(run.detection.legend_conflicts.map((c) => [c.code, c]));
      await api.saveShiftMapping(
        codes.map((c) => {
          const hit = byCode.get(c.code.toUpperCase());
          return hit ? { ...c, login: hit.roster_login, logout: hit.roster_logout } : c;
        }),
      );
      setNotice('Shift Mapping updated with the times written in the roster.');
      await analyze();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  async function approve() {
    if (!run || !w.roster || !w.rosterData) return;
    setConfirmOpen(false);
    setPhase('generating');
    setError(null);
    try {
      const res = await api.process({
        ...body(),
        selected_keys: null,
        allow_row_insertion: run.allow_row_insertion,
        approved: true,
        plan_hash: run.plan.plan_hash,
      });
      setResult(res);
      if (res.success) {
        // the uploads stay available until the page is refreshed (other pages keep working)
        setPhase('done');
      } else setPhase('failed');
    } catch (e) {
      setError(errorMessage(e));
      if (errorStatus(e) === 409) {
        setNotice('Something changed since the preview (for example a saved match or shift time). The preview was refreshed - please review it again.');
        await analyze();
      } else setPhase('failed');
    }
  }

  function cancel() {
    setRun(null);
    setIgnored({});
    setChoice({});
    setPhase('cancelled');
    setNotice('Processing cancelled. Nothing was written. Your uploaded files are kept - click Analyze & Update Roster to start again.');
  }

  const steps: AutoStep[] = useMemo(() => {
    if (run && phase !== 'running') {
      if (phase === 'done' && result?.success)
        return run.steps.map((s) => (s.status === 'pending' ? { ...s, status: 'done', detail: 'Done' } : s));
      return run.steps;
    }
    return STEP_LABELS.map((label, i) => ({
      label,
      status: (phase === 'running' ? (i < tick ? 'done' : i === tick ? 'pending' : 'skipped') : 'skipped') as StepStatus,
      detail: phase === 'running' && i === tick ? 'Working…' : '',
    }));
  }, [run, phase, tick, result]);

  const finished = steps.filter((s) => s.status === 'done' || s.status === 'warning').length;
  const progress = phase === 'idle' || phase === 'cancelled' ? 0 : Math.round((finished / STEP_LABELS.length) * 100);
  const stats = run?.stats;
  const rows = useMemo(() => (run?.plan.rows ?? []), [run]);
  const notFound = useMemo(() => (run?.plan.skipped ?? []).filter((s) => s.status === 'not_found'), [run]);
  const blockedEmployees = useMemo(() => (run?.plan.employees ?? []).filter((e) => e.status === 'blocked'), [run]);
  const unknownCodes = (run?.detection.codes ?? []).filter((c) => c.type === 'unknown' || (c.type === 'shift' && !c.login));

  return (
    <>
      <Box mb={3}>
        <Typography variant="h4" fontWeight={700} color="primary.dark" data-testid="app-title">
          Universal Roster Automation
        </Typography>
        <Typography color="text.secondary">
          Upload one or more employee shift rosters (several teams at once) and your RosterData template. The structure, month, names, dates and shift codes are
          detected automatically; you approve the result before the Excel file is generated.
        </Typography>
      </Box>

      {/* -------- 1. the two uploads, side by side -------- */}
      <Grid container spacing={3} data-testid="upload-row">
        <Grid size={{ xs: 12, md: 6 }}>
          <FileDropzone
            kind="shift_roster"
            title="Upload Employee Shift Roster"
            description="One or more team rosters (e.g. NOC, AWS, Security team): employee names with one shift code per day. Select several files at once or add them one by one (.xlsx, .xlsm, .xls)."
            extensions={['.xlsx', '.xlsm', '.xls']}
            file={w.roster}
            onChange={(f) => w.setFile('shift_roster', f)}
            extraFiles={w.extraRosters}
            onExtraFiles={w.addRosters}
            onRemoveExtra={(f) => w.removeRoster(f.file_id)}
          />
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <FileDropzone
            kind="roster_data"
            title="Upload RosterData Template"
            description="The template that receives the shift data. Its formatting is preserved; a separate output file is created (.xlsx)."
            extensions={['.xlsx']}
            file={w.rosterData}
            onChange={(f) => w.setFile('roster_data', f)}
          />
        </Grid>
      </Grid>

      {/* -------- 2. the primary action, directly below the uploads -------- */}
      <Stack alignItems="center" my={3} gap={1}>
        <Button
          variant="contained"
          size="large"
          disabled={!canStart}
          onClick={() => void analyze({})}
          startIcon={phase === 'running' ? <CircularProgress size={22} color="inherit" /> : <PlayArrowIcon />}
          sx={{ px: 6, py: 1.8, fontSize: 18, fontWeight: 700, letterSpacing: 0.6, borderRadius: 2, minWidth: { xs: '100%', sm: 420 } }}
          data-testid="analyze-button"
        >
          ANALYZE &amp; UPDATE ROSTER
        </Button>
        <Typography variant="caption" color="text.secondary">
          {w.bothUploaded
            ? w.extraRosters.length
              ? `${w.extraRosters.length + 1} team rosters and the template are ready.`
              : 'Both files are ready.'
            : 'Upload a roster and the template to enable this button.'}
        </Typography>
      </Stack>

      {/* -------- 3. progress and figures -------- */}
      <Card variant="outlined" sx={{ mb: 3 }}>
        <CardContent>
          <Stack direction="row" justifyContent="space-between" alignItems="center" mb={1}>
            <Typography variant="subtitle1" fontWeight={700}>Analysis Progress</Typography>
            <Typography variant="body2" color="text.secondary" data-testid="progress-text">
              {finished} / {STEP_LABELS.length} steps
            </Typography>
          </Stack>
          <LinearProgress
            variant={phase === 'running' || phase === 'generating' ? 'indeterminate' : 'determinate'}
            value={progress}
            sx={{ height: 10, borderRadius: 5, mb: 2 }}
          />
          <Grid container spacing={1.5}>
            <Grid size={{ xs: 6, sm: 4, lg: 2 }}><Metric label="Employees Detected" value={stats?.employees_detected ?? '—'} testId="stat-detected" /></Grid>
            <Grid size={{ xs: 6, sm: 4, lg: 2 }}><Metric label="Employees Matched" value={stats?.employees_matched ?? '—'} color="success.main" testId="stat-matched" /></Grid>
            <Grid size={{ xs: 6, sm: 4, lg: 2 }}><Metric label="Employees Skipped" value={stats?.employees_skipped ?? '—'} color="warning.main" testId="stat-skipped" /></Grid>
            <Grid size={{ xs: 6, sm: 4, lg: 2 }}><Metric label="Date Ranges Identified" value={stats?.date_ranges ?? '—'} testId="stat-ranges" /></Grid>
            <Grid size={{ xs: 6, sm: 4, lg: 2 }}>
              <Metric label="Validation Errors" value={stats ? (result ? result.summary.validation_errors : stats.validation_errors) : '—'}
                color={stats && (result ? result.summary.validation_errors : stats.validation_errors) ? 'error.main' : 'success.main'} testId="stat-errors" />
            </Grid>
            <Grid size={{ xs: 6, sm: 4, lg: 2 }}>
              <Metric label="Processing Status" value={PHASE_LABEL[phase]}
                color={phase === 'done' ? 'success.main' : phase === 'failed' || phase === 'blocked' ? 'error.main' : 'primary.main'} testId="stat-status" />
            </Grid>
          </Grid>
          <Accordion disableGutters elevation={0} sx={{ mt: 2, border: '1px solid', borderColor: 'divider', '&:before': { display: 'none' } }}
            defaultExpanded={false}>
            <AccordionSummary expandIcon={<ExpandMoreIcon />}>
              <Typography variant="body2" fontWeight={600}>Processing steps</Typography>
            </AccordionSummary>
            <AccordionDetails sx={{ pt: 0 }}>
              <Stack gap={0.6} data-testid="step-list">
                {steps.map((s, i) => (
                  <Stack key={s.label} direction="row" gap={1} alignItems="flex-start">
                    <StepIcon status={s.status} />
                    <Typography variant="body2" sx={{ minWidth: 300 }}>{i + 1}. {s.label}</Typography>
                    <Typography variant="body2" color="text.secondary">{s.detail}</Typography>
                  </Stack>
                ))}
              </Stack>
            </AccordionDetails>
          </Accordion>
        </CardContent>
      </Card>

      <ErrorAlert message={error} title="Something went wrong" />
      {notice && <Alert severity="info" sx={{ mb: 2 }} onClose={() => setNotice(null)}>{notice}</Alert>}

      {/* -------- 4. what was detected -------- */}
      {run && phase !== 'done' && (
        <Accordion disableGutters sx={{ mb: 2 }} defaultExpanded={run.needs_mapping}>
          <AccordionSummary expandIcon={<ExpandMoreIcon />}>
            <Typography fontWeight={700}>What was detected</Typography>
          </AccordionSummary>
          <AccordionDetails>
            <Grid container spacing={2}>
              <Grid size={{ xs: 12, md: 6 }}>
                <Typography variant="subtitle2" gutterBottom>
                  {(run.detection.roster.files?.length ?? 1) > 1
                    ? `Shift rosters · ${run.detection.roster.files!.length} teams`
                    : `Shift roster · ${run.detection.roster.filename}`}
                </Typography>
                {(run.detection.roster.files?.length ?? 1) > 1 && (
                  <Stack gap={0.5} mb={1.5} data-testid="detected-roster-files">
                    {run.detection.roster.files!.map((f) => (
                      <Typography key={f.file_id} variant="body2" color="text.secondary">
                        <b>{f.team}</b> · {f.filename} · {f.employees} employee{f.employees === 1 ? '' : 's'}
                        {f.sheets_used ? '' : ' · no usable sheet'}
                      </Typography>
                    ))}
                  </Stack>
                )}
                {run.detection.roster.sheets.map((s) => (
                  <Box key={s.sheet} mb={1.5}>
                    <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap">
                      <Chip size="small" label={s.sheet} color={s.used ? 'primary' : 'default'} />
                      {s.month && s.year && <Chip size="small" variant="outlined" label={`${MONTH_NAMES[s.month - 1]} ${s.year}`} />}
                      {s.needs_mapping && <Chip size="small" color="warning" label="Needs confirmation" />}
                    </Stack>
                    <Typography variant="body2" color="text.secondary" mt={0.5}>
                      {s.name_column ? `Names: column ${s.name_column}${s.name_header ? ` (${s.name_header})` : ''}` : 'Names: not found'}
                      {s.id_column ? ` · Employee ID: column ${s.id_column}` : ''}
                      {s.date_columns ? ` · Dates: ${s.date_columns}, row ${s.header_row}` : ''}
                      {s.employees ? ` · ${s.employees} employees` : ''}
                      {s.period_source ? ` · Period from ${s.period_source}` : ''}
                    </Typography>
                    {s.issues.filter((i) => i.level === 'error').map((i) => (
                      <Alert key={i.message} severity="warning" sx={{ mt: 0.5, py: 0 }}>{i.message}</Alert>
                    ))}
                  </Box>
                ))}
              </Grid>
              <Grid size={{ xs: 12, md: 6 }}>
                <Typography variant="subtitle2" gutterBottom>RosterData template · {run.detection.rosterdata.filename}</Typography>
                <Typography variant="body2" color="text.secondary">
                  Sheet '{run.detection.rosterdata.sheet}', header row {run.detection.rosterdata.header_row},{' '}
                  {run.detection.rosterdata.employees} employees, {Object.keys(run.detection.rosterdata.columns).length} columns recognised
                  {run.detection.rosterdata.missing_columns.length ? ` (not present: ${run.detection.rosterdata.missing_columns.join(', ')})` : ''}.
                </Typography>
                <Typography variant="subtitle2" mt={1.5} gutterBottom>Shift codes</Typography>
                <Stack direction="row" gap={0.8} flexWrap="wrap">
                  {run.detection.codes.map((c) => (
                    <Chip
                      key={`${c.team ?? ''}|${c.code}`}
                      size="small"
                      variant={c.type === 'shift' ? 'filled' : 'outlined'}
                      color={c.type === 'unknown' || (c.type === 'shift' && !c.login) ? 'warning' : 'default'}
                      label={`${c.team ? `${c.team}: ` : ''}${c.code} · ${c.type.replace('_', ' ')}${c.login ? ` ${c.login}–${c.logout}` : ''}`}
                    />
                  ))}
                </Stack>
              </Grid>
            </Grid>
          </AccordionDetails>
        </Accordion>
      )}

      {/* -------- 5. things that need the user -------- */}
      {run && phase !== 'done' && (
        <Stack gap={1.5} mb={2}>
          {run.needs_mapping && (
            <Alert
              severity="warning"
              action={<Button color="inherit" component={RouterLink} to="/analysis">Open column mapping</Button>}
            >
              <AlertTitle>The layout could not be identified with confidence</AlertTitle>
              {run.blockers.join(' ')} Use the visual column mapping to confirm where the names, dates and month are, then click
              Analyze &amp; Update Roster again.
            </Alert>
          )}
          {run.detection.legend_conflicts.length > 0 && (
            <Alert
              severity="warning"
              action={(run.detection.roster.files?.length ?? 1) > 1 ? undefined
                : <Button color="inherit" onClick={() => void adoptRosterTimes()}>Use roster times</Button>}
            >
              <AlertTitle>Shift times in the roster differ from the saved Shift Mapping</AlertTitle>
              {run.detection.legend_conflicts.map((c) => (
                <div key={`${c.team ?? ''}|${c.code}`}>
                  {c.team ? `${c.team} – ` : ''}{c.code}: roster says {c.roster_login}–{c.roster_logout}, saved mapping (used) is {c.saved_login}–{c.saved_logout}
                </div>
              ))}
              {(run.detection.roster.files?.length ?? 1) > 1 && (
                <div>The saved Shift Mapping applies to every team; change it on the Shift Mapping page if one team's times are right for all.</div>
              )}
            </Alert>
          )}
          {unknownCodes.length > 0 && (
            <Alert severity="warning" action={<Button color="inherit" component={RouterLink} to="/shift-mapping">Shift Mapping</Button>}>
              Codes needing review (no type or no shift time, so those days are left unchanged):{' '}
              {unknownCodes.map((c) => (c.team ? `${c.code} (${c.team})` : c.code)).join(', ')}
            </Alert>
          )}
          {run.review.length > 0 && (
            <Card variant="outlined" sx={{ borderColor: 'warning.main' }} data-testid="review-section">
              <CardContent>
                <Typography variant="h6">Employee matches to review ({run.review.length})</Typography>
                <Typography variant="body2" color="text.secondary" mb={1.5}>
                  These names could match more than one RosterData employee, or appear in more than one team roster, so nothing
                  was guessed. Choose the right employee (the choice is remembered for future rosters) or skip them.
                </Typography>
                <Stack gap={1.5}>
                  {run.review.map((item) => (
                    <Stack key={item.roster_key} direction={{ xs: 'column', md: 'row' }} gap={1.5} alignItems={{ md: 'center' }}>
                      <Box minWidth={200}>
                        <Typography fontWeight={600}>{item.roster_name}</Typography>
                        <Typography variant="caption" color="text.secondary">{item.message}</Typography>
                      </Box>
                      <TextField
                        select
                        size="small"
                        label="RosterData employee"
                        value={choice[item.roster_key] ?? ''}
                        onChange={(e) => setChoice({ ...choice, [item.roster_key]: e.target.value })}
                        sx={{ minWidth: 320 }}
                      >
                        {item.candidates.map((c) => (
                          <MenuItem key={c.employee_key} value={c.employee_key}>
                            {c.name} {c.employee_no ? `(${c.employee_no})` : ''} – {c.reason}
                          </MenuItem>
                        ))}
                        {run.rosterdata_employees
                          .filter((e) => !item.candidates.some((c) => c.employee_key === e.employee_key))
                          .map((e) => (
                            <MenuItem key={e.employee_key} value={e.employee_key}>
                              {e.name} {e.employee_no ? `(${e.employee_no})` : ''}
                            </MenuItem>
                          ))}
                      </TextField>
                      <Button variant="contained" disabled={!choice[item.roster_key]} onClick={() => void confirmMatch(item)}>
                        Confirm &amp; remember
                      </Button>
                      <Button color="inherit" onClick={() => void skip(item)}>Skip</Button>
                    </Stack>
                  ))}
                </Stack>
              </CardContent>
            </Card>
          )}
          {notFound.length > 0 && (
            <Alert severity="info" data-testid="not-found">
              Skipped – not in RosterData (no record is created): {notFound.map((s) => s.roster_name).join(', ')}
            </Alert>
          )}
          {blockedEmployees.length > 0 && (
            <Alert severity="warning">
              <AlertTitle>Matched but not updated</AlertTitle>
              {blockedEmployees.map((e) => (
                <div key={e.roster_key}><b>{e.employee_name}</b>: {e.blockers.join('; ')}</div>
              ))}
            </Alert>
          )}
          {run.dry_run_validation && !run.dry_run_validation.passed && (
            <Alert severity="error">
              <AlertTitle>Validation of the changes failed – the file cannot be generated</AlertTitle>
              {run.dry_run_validation.checks.filter((c) => c.status === 'fail').map((c) => (
                <div key={c.id}><b>{c.title}</b>: {c.details.slice(0, 3).join(' • ')}</div>
              ))}
            </Alert>
          )}
        </Stack>
      )}

      {/* -------- 6. preview & approval -------- */}
      {run && phase !== 'done' && rows.length > 0 && (
        <Card variant="outlined" sx={{ mb: 3 }}>
          <CardContent>
            <Stack direction={{ xs: 'column', sm: 'row' }} justifyContent="space-between" alignItems={{ sm: 'center' }} gap={1} mb={1.5}>
              <Box>
                <Typography variant="h6">Preview of the changes</Typography>
                <Typography variant="body2" color="text.secondary">
                  {stats?.rows_to_update ?? 0} row(s) updated · {stats?.rows_to_insert ?? 0} row(s) inserted · only confirmed matches are
                  changed; every other record stays exactly as it is.
                </Typography>
              </Box>
              <Stack direction="row" gap={1}>
                <Button color="inherit" variant="outlined" onClick={cancel} data-testid="cancel-button">Cancel Processing</Button>
                <Button
                  variant="contained"
                  color="success"
                  disabled={!run.can_approve || phase === 'generating'}
                  onClick={() => setConfirmOpen(true)}
                  data-testid="approve-button"
                >
                  Approve &amp; Generate Excel
                </Button>
              </Stack>
            </Stack>
            <TableContainer sx={{ maxHeight: 460 }}>
              <Table size="small" stickyHeader data-testid="preview-table">
                <TableHead>
                  <TableRow>
                    {['Employee Name', 'Employee ID', 'Previous Shift', 'New Shift', 'Start Date', 'End Date', 'Weekly Off', 'NextDayLogout', 'Update Status'].map((h) => (
                      <TableCell key={h} sx={{ fontWeight: 700, whiteSpace: 'nowrap' }}>{h}</TableCell>
                    ))}
                  </TableRow>
                </TableHead>
                <TableBody>
                  {rows.map((r, i) => (
                    <TableRow key={`${r.roster_key}-${i}`} hover sx={{ opacity: r.selected ? 1 : 0.55 }}>
                      <TableCell>{r.employee_name}</TableCell>
                      <TableCell>{r.employee_no || '—'}</TableCell>
                      <TableCell>{r.previous_shift}</TableCell>
                      <TableCell>
                        <Stack direction="row" gap={0.8} alignItems="center">
                          <ShiftChip code={r.new_shift} />
                          <Typography variant="caption" color="text.secondary">{r.login && `${r.login}–${r.logout}`}</Typography>
                        </Stack>
                      </TableCell>
                      <TableCell>{fmtDate(r.start_date)}</TableCell>
                      <TableCell>{fmtDate(r.end_date)}</TableCell>
                      <TableCell>{r.weekly_off.join(', ') || '—'}</TableCell>
                      <TableCell>{r.next_day_logout ? 'Y' : '—'}</TableCell>
                      <TableCell>
                        <Chip size="small" label={r.status} color={r.state === 'blocked' ? 'error' : r.state === 'insert' ? 'info' : 'success'} />
                        {r.notes.map((n) => (
                          <Typography key={n} variant="caption" color="text.secondary" display="block" mt={0.5} maxWidth={320}>
                            {n}
                          </Typography>
                        ))}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          </CardContent>
        </Card>
      )}

      {/* -------- 7. result & download -------- */}
      {result && (
        <Card variant="outlined" sx={{ mb: 3, borderColor: result.success ? 'success.main' : 'error.main', borderWidth: 2 }} data-testid="result-card">
          <CardContent>
            <Typography variant="h6" color={result.success ? 'success.dark' : 'error'}>{result.message}</Typography>
            <Typography variant="body2" color="text.secondary" mb={2}>
              {result.summary.employees_updated} employee(s) updated · {result.summary.rows_updated} row(s) updated ·{' '}
              {result.summary.rows_inserted} row(s) inserted · {result.summary.employees_skipped} skipped ·{' '}
              {result.summary.validation_errors} validation error(s)
            </Typography>
            <Stack direction="row" gap={2} flexWrap="wrap" alignItems="center">
            {result.success && result.file_id && (
              <Button
                variant="contained"
                size="large"
                color="success"
                startIcon={<DownloadIcon />}
                onClick={() => api.download(result.file_id!, result.filename ?? 'RosterData_Updated.xlsx').catch((e) => setError(errorMessage(e)))}
                sx={{ px: 5, py: 1.5, fontSize: 17, fontWeight: 700 }}
                data-testid="download-button"
              >
                DOWNLOAD UPDATED ROSTERDATA EXCEL
              </Button>
            )}
            {NEXT_MONTH_ENABLED && result.success && (
              <Button
                variant="outlined"
                size="large"
                color="primary"
                startIcon={nextBusy ? <CircularProgress size={18} /> : <NextMonthIcon />}
                disabled={nextBusy}
                onClick={() => void createNextMonth()}
                sx={{ px: 3, py: 1.5, fontSize: 15, fontWeight: 700 }}
                data-testid="next-month-button"
              >
                CREATE NEXT MONTH SHIFT ROSTER
              </Button>
            )}
            </Stack>
            {NEXT_MONTH_ENABLED && nextMonth && (
              <Stack gap={1} mt={2} data-testid="next-month-files">
                <Typography variant="subtitle2">Next month shift roster - one file per uploaded roster</Typography>
                {nextMonth.map((f) =>
                  f.error ? (
                    <Alert key={f.source_filename} severity="error">{f.source_filename}: {f.error}</Alert>
                  ) : (
                    <Stack key={f.file_id} direction={{ xs: 'column', sm: 'row' }} gap={1.5} alignItems={{ sm: 'center' }}>
                      <Button
                        variant="contained"
                        startIcon={<DownloadIcon />}
                        onClick={() => api.download(f.file_id!, f.filename!).catch((e) => setError(errorMessage(e)))}
                        sx={{ textTransform: 'none', fontWeight: 600, whiteSpace: 'nowrap', flexShrink: 0 }}
                      >
                        {f.filename}
                      </Button>
                      <Typography variant="body2" color="text.secondary">
                        {f.month} · {f.employees} employee(s) · weekly rotation {f.rotation?.replace(/ -> /g, ' → ')}
                        {f.fixed ? ` · ${f.fixed} kept on their single shift` : ''}
                      </Typography>
                    </Stack>
                  ),
                )}
                <Typography variant="caption" color="text.secondary">
                  Weekly offs stay on the same weekdays; leave and holidays are not copied. Please review the roster before sharing it.
                </Typography>
              </Stack>
            )}
            <Typography variant="caption" display="block" color="text.secondary" mt={1.5}>
              The original upload was not changed. Previous outputs stay available on the Processing History page.
            </Typography>
          </CardContent>
        </Card>
      )}

      <Dialog open={confirmOpen} onClose={() => setConfirmOpen(false)}>
        <DialogTitle>Generate the updated RosterData workbook?</DialogTitle>
        <DialogContent>
          <Typography>
            {stats?.employees_selected ?? 0} employee(s) will be written ({stats?.rows_to_update ?? 0} row(s) updated,{' '}
            {stats?.rows_to_insert ?? 0} inserted). Every other record and all formatting stay unchanged. The result is saved as a
            new file; your upload is not modified.
          </Typography>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setConfirmOpen(false)}>Back</Button>
          <Button variant="contained" color="success" onClick={() => void approve()} data-testid="confirm-approve">
            Approve &amp; Generate Excel
          </Button>
        </DialogActions>
      </Dialog>
    </>
  );
}
