import { useState } from 'react';
import { Link as RouterLink } from 'react-router-dom';
import {
  Accordion,
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  LinearProgress,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
} from '@mui/material';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
import { EmptyState, ErrorAlert, IssueList, PageHeader, Section, ShiftChip } from '../components/common';
import { RosterDataMappingDialog, RosterMappingDialog } from '../components/MappingDialogs';
import { useWorkflow } from '../hooks/useWorkflow';
import { FIELD_LABELS, colLetter, fmtDate, fmtRange } from '../services/format';
import type { RosterSheet } from '../types';

export default function AnalysisPage() {
  const w = useWorkflow();
  const { analysis, analyzing, analysisError } = w;
  const [sheetDlg, setSheetDlg] = useState<RosterSheet | null>(null);
  const [dataDlg, setDataDlg] = useState(false);

  if (!w.bothUploaded) {
    return (
      <>
        <PageHeader title="Roster Analysis" />
        <EmptyState title="Nothing to analyse yet" text="Upload the employee shift roster and the RosterData workbook first." to="/upload" action="Go to upload" />
      </>
    );
  }
  const rd = analysis?.rosterdata;

  return (
    <>
      <PageHeader
        title="Roster Analysis"
        subtitle="Structure detected dynamically from the uploaded workbooks – nothing is hard-coded."
        actions={
          <>
            <Button variant="outlined" onClick={w.refreshAnalysis} disabled={analyzing}>Re-analyse</Button>
            <Button variant="contained" component={RouterLink} to="/matching" disabled={!analysis}>Next: employee matching</Button>
          </>
        }
      />
      {analyzing && <LinearProgress sx={{ mb: 2 }} />}
      <ErrorAlert message={analysisError} title="Analysis failed" />
      {w.extraRosters.length > 0 && (
        <Alert severity="info" sx={{ mb: 2 }}>
          {w.extraRosters.length + 1} team rosters are analysed together (sheet names are shown as "team · sheet"). A column
          mapping changed on this page applies to the first roster ({w.roster?.filename}) only.
        </Alert>
      )}
      {!analysis && analyzing && <Stack alignItems="center" py={6}><CircularProgress /></Stack>}

      {analysis && rd && (
        <>
          {analysis.blockers.map((b) => <Alert key={b} severity="error" sx={{ mb: 1 }}>{b}</Alert>)}
          <IssueList issues={analysis.issues} />

          <Section title="Shift roster – worksheets" subtitle={`${analysis.roster.file.filename} · ${analysis.roster.employee_count} employees`}>
            <TableContainer>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>Sheet</TableCell><TableCell>Period</TableCell><TableCell align="right">Days</TableCell>
                    <TableCell align="right">Employees</TableCell><TableCell>Detection</TableCell><TableCell>Layout</TableCell><TableCell />
                  </TableRow>
                </TableHead>
                <TableBody>
                  {analysis.roster.sheets.map((s) => (
                    <TableRow key={s.sheet} hover>
                      <TableCell><b>{s.sheet}</b></TableCell>
                      <TableCell>{s.period ? fmtRange(s.period.start, s.period.end) : '—'}</TableCell>
                      <TableCell align="right">{s.date_count}</TableCell>
                      <TableCell align="right">{s.employee_count}</TableCell>
                      <TableCell>
                        <Chip
                          size="small"
                          color={!s.include ? 'default' : s.needs_mapping ? 'warning' : 'success'}
                          label={!s.include ? 'Skipped' : s.needs_mapping ? 'Needs mapping' : `${Math.round(s.confidence * 100)}% confident`}
                        />
                      </TableCell>
                      <TableCell sx={{ color: 'text.secondary', fontSize: 12 }}>
                        {s.mapping.header_row ? `dates row ${s.mapping.header_row}, names col ${colLetter(s.mapping.name_col)}, ${colLetter(s.mapping.first_date_col)}–${colLetter(s.mapping.last_date_col)}` : s.state}
                      </TableCell>
                      <TableCell align="right">
                        <Button size="small" onClick={() => setSheetDlg(s)} color={s.needs_mapping ? 'warning' : 'primary'}>
                          {s.needs_mapping ? 'Map columns' : 'Adjust'}
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
            {analysis.roster.sheets.flatMap((s) => s.issues.map((i, n) => <Alert key={s.sheet + n} severity={i.level === 'error' ? 'error' : i.level === 'warning' ? 'warning' : 'info'} variant="outlined" sx={{ mt: 1 }}>{s.sheet}: {i.message}</Alert>))}
          </Section>

          <Section title="Shift codes found" subtitle="Times come from the Shift Mapping page – none are invented.">
            <Stack direction="row" gap={1} flexWrap="wrap">
              {analysis.roster.codes.map((c) => (
                <Chip
                  key={c.code}
                  variant="outlined"
                  color={c.type === 'shift' && !c.login ? 'error' : 'default'}
                  label={`${c.code} · ${c.count} day${c.count === 1 ? '' : 's'} · ${c.type === 'shift' ? (c.login ? `${c.login}–${c.logout}` : 'no times mapped!') : c.type.replace('_', ' ')}`}
                />
              ))}
            </Stack>
          </Section>

          <Section title="Employees and calculated shift ranges" subtitle="Each range becomes one RosterData row: one shift, one set of weekly offs.">
            {analysis.roster.employees.map((e) => (
              <Accordion key={e.key} disableGutters variant="outlined" sx={{ mb: 1 }}>
                <AccordionSummary expandIcon={<ExpandMoreIcon />}>
                  <Stack direction="row" gap={1.5} alignItems="center" flexWrap="wrap" width="100%">
                    <Typography fontWeight={700} minWidth={170}>{e.name}</Typography>
                    <Typography variant="body2" color="text.secondary">
                      {e.period ? fmtRange(e.period.start, e.period.end) : 'no dates'} · {e.ranges.length} range{e.ranges.length === 1 ? '' : 's'}
                    </Typography>
                    {e.duplicate && <Chip size="small" color="warning" label="Duplicate name" />}
                    {e.blockers.length > 0 && <Chip size="small" color="error" label="Needs review" />}
                    {e.uncovered.length > 0 && <Chip size="small" color="warning" label={`${e.uncovered.length} day(s) not covered`} />}
                  </Stack>
                </AccordionSummary>
                <AccordionDetails>
                  <IssueList issues={e.issues} />
                  {e.blockers.map((b) => <Alert key={b} severity="error" sx={{ mb: 1 }}>{b}</Alert>)}
                  <TableContainer>
                    <Table size="small">
                      <TableHead>
                        <TableRow>
                          <TableCell>Shift</TableCell><TableCell>Start date</TableCell><TableCell>End date</TableCell>
                          <TableCell>Weekly off</TableCell><TableCell>Login</TableCell><TableCell>Logout</TableCell><TableCell>Next-day logout</TableCell>
                        </TableRow>
                      </TableHead>
                      <TableBody>
                        {e.ranges.map((r, i) => (
                          <TableRow key={i}>
                            <TableCell><ShiftChip code={r.shift} /></TableCell>
                            <TableCell>{fmtDate(r.start)}</TableCell>
                            <TableCell>{fmtDate(r.end)}</TableCell>
                            <TableCell>{r.weekly_off.join(', ') || '—'}</TableCell>
                            <TableCell>{r.login ?? <Chip size="small" color="error" label="not mapped" />}</TableCell>
                            <TableCell>{r.logout ?? '—'}</TableCell>
                            <TableCell>{r.next_day_logout ? 'Y' : ''}</TableCell>
                          </TableRow>
                        ))}
                      </TableBody>
                    </Table>
                  </TableContainer>
                  {e.uncovered.length > 0 && (
                    <Alert severity="warning" variant="outlined" sx={{ mt: 1 }}>
                      Not expressible as a shift range (flagged for manual review, nothing invented):{' '}
                      {e.uncovered.map((u) => `${fmtDate(u.date)} (${u.code || 'blank'})`).join(', ')}
                    </Alert>
                  )}
                </AccordionDetails>
              </Accordion>
            ))}
          </Section>

          <Section
            title="RosterData workbook"
            subtitle={`${rd.file.filename} · sheet “${rd.sheet}” · header row ${rd.header_row} · ${rd.employee_count} employees in ${rd.row_count} rows`}
            actions={<Button size="small" variant="outlined" onClick={() => setDataDlg(true)}>{rd.needs_mapping ? 'Map columns' : 'Adjust columns'}</Button>}
          >
            <IssueList issues={rd.issues} />
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
              {Object.entries(rd.columns).map(([field, c]) => (
                <Chip key={field} size="small" variant="outlined" label={`${FIELD_LABELS[field] ?? field} → ${c.letter}`} title={c.header} />
              ))}
              {rd.missing_columns.map((f) => (
                <Chip key={f} size="small" color={rd.required_missing.includes(f) ? 'error' : 'default'} variant="outlined" label={`${FIELD_LABELS[f] ?? f} – not found`} />
              ))}
            </Box>
            {rd.insertion_blockers.length > 0 && (
              <Alert severity="warning" variant="outlined" sx={{ mt: 2 }}>
                Extra rows cannot be inserted safely: {rd.insertion_blockers.join(' ')}
              </Alert>
            )}
          </Section>
        </>
      )}

      <RosterMappingDialog
        sheet={sheetDlg}
        open={!!sheetDlg}
        onClose={() => setSheetDlg(null)}
        onSave={(ov) => {
          if (sheetDlg) w.setRosterOverride(sheetDlg.sheet, ov);
          setSheetDlg(null);
        }}
      />
      <RosterDataMappingDialog
        info={rd ?? null}
        open={dataDlg}
        onClose={() => setDataDlg(false)}
        onSave={(ov) => {
          w.setRosterDataOverride(ov);
          setDataDlg(false);
        }}
      />
    </>
  );
}
