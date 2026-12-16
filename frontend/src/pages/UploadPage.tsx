import { Link as RouterLink } from 'react-router-dom';
import { Alert, Box, Button, CircularProgress, Stack, Step, StepLabel, Stepper, Typography } from '@mui/material';
import Grid from '@mui/material/Grid2';
import FileDropzone from '../components/FileDropzone';
import { ErrorAlert, PageHeader } from '../components/common';
import { useWorkflow } from '../hooks/useWorkflow';

export default function UploadPage() {
  const {
    roster, rosterData, bothUploaded, setFile, analysis, analyzing, analysisError, resetAll,
    extraRosters, addRosters, removeRoster,
  } = useWorkflow();
  const step = !bothUploaded ? (roster || rosterData ? 1 : 0) : analysis ? 3 : 2;

  return (
    <>
      <PageHeader
        title="Excel Upload"
        subtitle="Upload the employee shift roster and the RosterData workbook. Processing starts only when both are uploaded."
        actions={(roster || rosterData) && <Button color="inherit" onClick={resetAll}>Clear both files</Button>}
      />
      <Stepper activeStep={step} alternativeLabel sx={{ mb: 3 }}>
        {['Shift roster', 'RosterData workbook', 'Analysis', 'Review & update'].map((l) => (
          <Step key={l}><StepLabel>{l}</StepLabel></Step>
        ))}
      </Stepper>

      <Grid container spacing={3}>
        <Grid size={{ xs: 12, md: 6 }}>
          <FileDropzone
            kind="shift_roster"
            title="1 · Employee Shift Roster(s)"
            description="One or more team rosters with employee names and one shift code per day."
            extensions={['.xlsx', '.xlsm', '.xls']}
            file={roster}
            onChange={(f) => setFile('shift_roster', f)}
            extraFiles={extraRosters}
            onExtraFiles={addRosters}
            onRemoveExtra={(f) => removeRoster(f.file_id)}
          />
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <FileDropzone
            kind="roster_data"
            title="2 · RosterData workbook"
            description="The upload template that will receive the updated shift data (.xlsx only – its formatting is preserved)."
            extensions={['.xlsx']}
            file={rosterData}
            onChange={(f) => setFile('roster_data', f)}
          />
        </Grid>
      </Grid>

      <Box mt={3}>
        {!bothUploaded && (
          <Alert severity="info">
            {roster || rosterData ? 'One more file is needed before the analysis can start.' : 'Upload both Excel files to begin.'}
          </Alert>
        )}
        {bothUploaded && analyzing && (
          <Stack direction="row" gap={1.5} alignItems="center"><CircularProgress size={22} /><Typography>Analysing both workbooks…</Typography></Stack>
        )}
        <ErrorAlert message={analysisError} title="Analysis failed" />
        {bothUploaded && analysis && (
          <Alert
            severity={analysis.ready ? 'success' : 'warning'}
            action={<Button color="inherit" size="small" component={RouterLink} to="/analysis">View analysis</Button>}
          >
            {analysis.ready
              ? `Both workbooks were analysed: ${analysis.roster.employee_count} roster employees and ${analysis.rosterdata.employee_count} RosterData employees found.`
              : 'The analysis needs your attention before updating – see the Roster Analysis page.'}
          </Alert>
        )}
        <Alert severity="info" variant="outlined" sx={{ mt: 2 }}>
          Uploaded files are stored temporarily on the server (not publicly accessible), are never executed (macros are ignored) and
          stay available until you refresh the page (then they expire on the server). The original RosterData file is never overwritten – a separate output file is created.
        </Alert>
      </Box>
    </>
  );
}
