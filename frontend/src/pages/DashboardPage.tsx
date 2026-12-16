import { useMemo } from 'react';
import { Link as RouterLink } from 'react-router-dom';
import { Alert, Box, Button, Chip, Stack, Typography } from '@mui/material';
import Grid from '@mui/material/Grid2';
import PeopleIcon from '@mui/icons-material/PeopleAltOutlined';
import LinkIcon from '@mui/icons-material/LinkOutlined';
import EditIcon from '@mui/icons-material/EditNoteOutlined';
import SearchOffIcon from '@mui/icons-material/PersonSearchOutlined';
import ErrorIcon from '@mui/icons-material/ReportProblemOutlined';
import StatusIcon from '@mui/icons-material/TaskAltOutlined';
import { Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { PageHeader, Section, StatCard } from '../components/common';
import { useWorkflow } from '../hooks/useWorkflow';
import { useHistory } from '../hooks/useHistory';
import { fmtDateTime } from '../services/format';

const COLORS = { green: '#2e7d32', amber: '#ed8c00', red: '#c62828', brand: '#005139', grey: '#9aa5b4', teal: '#00838f' };

export default function DashboardPage() {
  const { analysis, matching, preview, result, roster, rosterData } = useWorkflow();
  const { data: history, error: historyError, loading } = useHistory();
  const last = history?.stats.last ?? null;

  const live = !!analysis && !!matching;
  const total = live ? matching!.summary.total : last?.total_employees ?? 0;
  const matched = live ? matching!.summary.matched : last?.employees_matched ?? 0;
  const notFound = live ? matching!.summary.not_found : last ? Math.max(0, last.total_employees - last.employees_matched) : 0;
  const updated = result?.success ? result.summary.employees_updated : last?.employees_updated ?? 0;
  const errors =
    result?.validation.failed ??
    preview?.dry_run_validation?.failed ??
    (last ? last.validation_errors ?? 0 : 0);
  const lastStatus = result ? (result.success ? 'Completed' : 'Failed') : last?.status ?? 'No runs yet';

  const shiftData = useMemo(
    () => (analysis?.roster.codes ?? []).filter((c) => c.type === 'shift').map((c) => ({ code: c.code, days: c.count })),
    [analysis],
  );
  const matchData = useMemo(() => {
    if (!matching) return [];
    const s = matching.summary;
    return [
      { name: 'Matched', value: s.matched, color: COLORS.green },
      { name: 'Needs confirmation', value: s.suggested + s.ambiguous, color: COLORS.amber },
      { name: 'Not found', value: s.not_found, color: COLORS.red },
      { name: 'Ignored', value: s.ignored, color: COLORS.grey },
    ].filter((d) => d.value > 0);
  }, [matching]);
  const runData = useMemo(
    () =>
      [...(history?.items ?? [])]
        .slice(0, 10)
        .reverse()
        .map((h) => ({
          run: new Date(h.timestamp).toLocaleString(undefined, { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }),
          Updated: h.employees_updated,
          Matched: h.employees_matched,
        })),
    [history],
  );

  return (
    <>
      <PageHeader
        title="Dashboard"
        subtitle="Overview of the current roster workflow and previous processing runs."
        actions={
          <Button variant="contained" component={RouterLink} to="/upload">
            {roster && rosterData ? 'Continue workflow' : 'Start new update'}
          </Button>
        }
      />
      {historyError && <Alert severity="warning" sx={{ mb: 2 }}>{historyError}</Alert>}
      {!live && last && (
        <Alert severity="info" sx={{ mb: 2 }}>
          Showing figures of the last processing run ({fmtDateTime(last.timestamp)}). Upload new files to see live numbers.
        </Alert>
      )}

      <Grid container spacing={2.5} mb={3}>
        <Grid size={{ xs: 12, sm: 6, lg: 4 }}>
          <StatCard title="Total Employees" value={total} icon={<PeopleIcon />} caption="listed in the shift roster" loading={loading} />
        </Grid>
        <Grid size={{ xs: 12, sm: 6, lg: 4 }}>
          <StatCard title="Employees Matched" value={matched} icon={<LinkIcon />} color="success" caption="found in RosterData" loading={loading} />
        </Grid>
        <Grid size={{ xs: 12, sm: 6, lg: 4 }}>
          <StatCard title="Employees Updated" value={updated} icon={<EditIcon />} color="info" caption="written to the output workbook" loading={loading} />
        </Grid>
        <Grid size={{ xs: 12, sm: 6, lg: 4 }}>
          <StatCard title="Employees Not Found" value={notFound} icon={<SearchOffIcon />} color="warning" caption="not in RosterData – never updated" loading={loading} />
        </Grid>
        <Grid size={{ xs: 12, sm: 6, lg: 4 }}>
          <StatCard title="Validation Errors" value={errors} icon={<ErrorIcon />} color={errors ? 'error' : 'success'} caption="in the latest validation" loading={loading} />
        </Grid>
        <Grid size={{ xs: 12, sm: 6, lg: 4 }}>
          <StatCard
            title="Last Processing Status"
            value={lastStatus}
            icon={<StatusIcon />}
            color={lastStatus === 'Completed' ? 'success' : lastStatus === 'Failed' ? 'error' : 'secondary'}
            caption={last ? fmtDateTime(last.timestamp) : 'nothing processed yet'}
            loading={loading}
          />
        </Grid>
      </Grid>

      <Grid container spacing={2.5}>
        <Grid size={{ xs: 12, md: 6 }}>
          <Section title="Employee matching" subtitle="Result of matching the roster against RosterData">
            {matchData.length ? (
              <Box height={260}>
                <ResponsiveContainer>
                  <PieChart>
                    <Pie data={matchData} dataKey="value" nameKey="name" innerRadius={55} outerRadius={90} paddingAngle={2} label isAnimationActive={false}>
                      {matchData.map((d) => <Cell key={d.name} fill={d.color} />)}
                    </Pie>
                    <Tooltip />
                    <Legend />
                  </PieChart>
                </ResponsiveContainer>
              </Box>
            ) : (
              <Typography color="text.secondary">Upload both workbooks to see the matching result.</Typography>
            )}
          </Section>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Section title="Shift distribution" subtitle="Roster days per shift code in the uploaded roster">
            {shiftData.length ? (
              <Box height={260}>
                <ResponsiveContainer>
                  <BarChart data={shiftData}>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="code" />
                    <YAxis allowDecimals={false} />
                    <Tooltip />
                    <Bar dataKey="days" name="Days" fill={COLORS.brand} radius={[4, 4, 0, 0]} isAnimationActive={false} />
                  </BarChart>
                </ResponsiveContainer>
              </Box>
            ) : (
              <Typography color="text.secondary">Upload a shift roster to see the shift distribution.</Typography>
            )}
          </Section>
        </Grid>
        <Grid size={12}>
          <Section
            title="Processing runs"
            subtitle="Employees matched and updated per run (latest 10)"
            actions={last ? <Chip size="small" label={`${history?.stats.runs ?? 0} runs · ${history?.stats.completed ?? 0} completed`} /> : undefined}
          >
            {runData.length ? (
              <Box height={260}>
                <ResponsiveContainer>
                  <BarChart data={runData}>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="run" />
                    <YAxis allowDecimals={false} />
                    <Tooltip />
                    <Legend />
                    <Bar dataKey="Matched" fill={COLORS.grey} radius={[4, 4, 0, 0]} isAnimationActive={false} />
                    <Bar dataKey="Updated" fill={COLORS.brand} radius={[4, 4, 0, 0]} isAnimationActive={false} />
                  </BarChart>
                </ResponsiveContainer>
              </Box>
            ) : (
              <Stack alignItems="flex-start" gap={1}>
                <Typography color="text.secondary">No processing runs yet.</Typography>
              </Stack>
            )}
          </Section>
        </Grid>
      </Grid>
    </>
  );
}
