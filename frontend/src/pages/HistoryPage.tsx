import { useState } from 'react';
import { Button, Chip, LinearProgress, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Tooltip, Typography } from '@mui/material';
import DownloadIcon from '@mui/icons-material/DownloadOutlined';
import { ErrorAlert, PageHeader, Section } from '../components/common';
import { useHistory } from '../hooks/useHistory';
import { api, errorMessage } from '../services/api';
import { fmtDateTime } from '../services/format';

export default function HistoryPage() {
  const { data, loading, error, reload } = useHistory();
  const [dlError, setDlError] = useState<string | null>(null);
  const items = data?.items ?? [];

  return (
    <>
      <PageHeader title="Processing History" subtitle="Every processing run, with the generated file for re-download while it is still retained." actions={<Button variant="outlined" onClick={reload}>Refresh</Button>} />
      {loading && <LinearProgress sx={{ mb: 2 }} />}
      <ErrorAlert message={error ?? dlError} />
      <Section title={`${items.length} run${items.length === 1 ? '' : 's'}`}>
        {items.length === 0 && !loading ? (
          <Typography color="text.secondary">No processing runs yet.</Typography>
        ) : (
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Processing date</TableCell><TableCell>Original roster file</TableCell><TableCell>RosterData file</TableCell>
                  <TableCell align="right">Matched</TableCell><TableCell align="right">Updated</TableCell>
                  <TableCell align="right">Skipped</TableCell><TableCell>Status</TableCell><TableCell align="right">Download</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {items.map((h) => (
                  <TableRow key={h.id} hover>
                    <TableCell>{fmtDateTime(h.timestamp)}</TableCell>
                    <TableCell>{h.roster_filename}</TableCell>
                    <TableCell>{h.rosterdata_filename}</TableCell>
                    <TableCell align="right">{h.employees_matched}</TableCell>
                    <TableCell align="right">{h.employees_updated}</TableCell>
                    <TableCell align="right">{h.employees_skipped ?? Math.max(0, h.total_employees - h.employees_updated)}</TableCell>
                    <TableCell>
                      <Tooltip title={h.error ?? ''}>
                        <Chip size="small" color={h.status === 'Completed' ? 'success' : 'error'} label={h.status} />
                      </Tooltip>
                    </TableCell>
                    <TableCell align="right">
                      {h.output_file_id && h.output_available ? (
                        <Button
                          size="small"
                          startIcon={<DownloadIcon />}
                          onClick={() => api.download(h.output_file_id!, h.output_filename ?? 'RosterData_Updated.xlsx').catch((e) => setDlError(errorMessage(e)))}
                        >
                          Download
                        </Button>
                      ) : (
                        <Typography variant="caption" color="text.secondary">{h.output_file_id ? 'expired' : '—'}</Typography>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        )}
      </Section>
    </>
  );
}
