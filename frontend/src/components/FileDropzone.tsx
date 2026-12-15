import { useRef, useState, type DragEvent } from 'react';
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  LinearProgress,
  Stack,
  Typography,
} from '@mui/material';
import CloudUploadIcon from '@mui/icons-material/CloudUploadOutlined';
import DescriptionIcon from '@mui/icons-material/DescriptionOutlined';
import { api, errorMessage } from '../services/api';
import { formatBytes } from '../services/format';
import type { UploadKind, UploadedFile } from '../types';

interface Props {
  kind: UploadKind;
  title: string;
  description: string;
  extensions: string[];
  file: UploadedFile | null;
  onChange: (file: UploadedFile | null) => void;
  maxMb?: number;
  /** overrides the data-testid suffix (default: the upload kind) */
  testId?: string;
  /** multi-file mode (several team rosters): further files are added instead of replacing the first */
  extraFiles?: UploadedFile[];
  onExtraFiles?: (files: UploadedFile[]) => void;
  onRemoveExtra?: (file: UploadedFile) => void;
}

/** Drag & drop / browse upload card with validation, progress and replace/remove. */
export default function FileDropzone({
  kind, title, description, extensions, file, onChange, maxMb = 20, testId,
  extraFiles = [], onExtraFiles, onRemoveExtra,
}: Props) {
  const multi = !!onExtraFiles;
  const tid = testId ?? kind;
  const input = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const busy = progress !== null;

  function problem(f: File): string | null {
    const ext = f.name.includes('.') ? '.' + f.name.split('.').pop()!.toLowerCase() : '';
    if (!extensions.includes(ext)) return `"${f.name}" is not allowed. Accepted file types: ${extensions.join(', ')}.`;
    if (f.size === 0) return `"${f.name}" is empty.`;
    if (f.size > maxMb * 1024 * 1024) return `"${f.name}" is ${formatBytes(f.size)}; the limit is ${maxMb} MB.`;
    return null;
  }

  async function handle(list: FileList | File[] | null | undefined) {
    const files = Array.from(list ?? []);
    if (!files.length || busy) return;
    setError(null);
    const chosen = multi ? files : files.slice(0, 1);
    const problems = chosen.map(problem).filter((x): x is string => !!x);
    if (problems.length) {
      setError(problems.join(' '));
      return;
    }
    setProgress(0);
    const added: UploadedFile[] = [];
    let first: UploadedFile | null = null;
    try {
      for (const f of chosen) {
        const uploaded = await api.upload(kind, f, setProgress);
        if (multi && (file || first)) added.push(uploaded);
        else first = uploaded;
      }
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setProgress(null);
      if (input.current) input.current.value = '';
      if (first) {
        const previous = file;
        onChange(first);
        if (previous) api.removeUpload(previous.file_id).catch(() => undefined);   // replaced file is discarded
      }
      if (added.length) onExtraFiles?.(added);
    }
  }

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDrag(false);
    void handle(e.dataTransfer.files);
  };

  return (
    <Card sx={{ height: '100%' }}>
      <CardContent>
        <Typography variant="h6">{title}</Typography>
        <Typography variant="body2" color="text.secondary" mb={2}>{description}</Typography>

        <Box
          role="button"
          tabIndex={0}
          aria-label={`Upload ${title}`}
          onClick={() => !busy && input.current?.click()}
          onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && input.current?.click()}
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
          onDragLeave={() => setDrag(false)}
          onDrop={onDrop}
          sx={{
            border: '2px dashed', borderColor: drag ? 'primary.main' : 'divider', borderRadius: 2, p: 3,
            textAlign: 'center', cursor: busy ? 'progress' : 'pointer', bgcolor: drag ? 'rgba(11,92,171,0.06)' : '#fafbfd',
            transition: 'all .15s', '&:hover': { borderColor: 'primary.light' },
          }}
        >
          <CloudUploadIcon color="primary" sx={{ fontSize: 40 }} />
          <Typography fontWeight={600}>{multi
              ? file ? 'Drop more team rosters here to add them' : 'Drag & drop one or more Excel files here'
              : file ? 'Drop a file here to replace it' : 'Drag & drop your Excel file here'}</Typography>
          <Typography variant="body2" color="text.secondary">or</Typography>
          <Button size="small" variant="outlined" sx={{ mt: 0.5 }} disabled={busy}>
            {multi ? (file ? 'Add another roster' : 'Browse files') : file ? 'Browse to replace' : 'Browse files'}
          </Button>
          <Typography variant="caption" display="block" color="text.secondary" mt={1}>
            {extensions.join(' · ')} · max {maxMb} MB
          </Typography>
          {multi && (
            <Typography variant="caption" display="block" color="text.secondary" data-testid={`multi-hint-${tid}`}>
              Several rosters: hold Ctrl (or Shift) while clicking files in the window, or add them one after another.
            </Typography>
          )}
          <input
            ref={input}
            hidden
            type="file"
            data-testid={`file-input-${tid}`}
            accept={extensions.join(',')}
            multiple={multi}
            onChange={(e) => void handle(e.target.files)}
          />
        </Box>

        {busy && (
          <Box mt={2}>
            <Typography variant="caption" color="text.secondary">
              Uploading… {progress}%
            </Typography>
            <LinearProgress variant="determinate" value={progress ?? 0} sx={{ mt: 0.5, height: 8, borderRadius: 4 }} />
          </Box>
        )}
        {error && <Alert severity="error" sx={{ mt: 2 }} onClose={() => setError(null)}>{error}</Alert>}

        {file && !busy && (
          <Stack mt={2} gap={1}>
            <Stack direction="row" gap={1.5} alignItems="center">
              <DescriptionIcon color="success" />
              <Box minWidth={0} flexGrow={1}>
                <Typography fontWeight={600} noWrap title={file.filename} data-testid={`file-name-${tid}`}>
                  {file.filename}
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  {formatBytes(file.size)} · {file.sheets.length} sheet{file.sheets.length === 1 ? '' : 's'}
                </Typography>
              </Box>
              <Button
                size="small"
                color="inherit"
                onClick={() => {
                  api.removeUpload(file.file_id).catch(() => undefined);
                  onChange(null);
                }}
              >
                Remove
              </Button>
            </Stack>
            <Stack direction="row" gap={0.5} flexWrap="wrap">
              {file.sheets.slice(0, 6).map((s) => <Chip key={s} size="small" variant="outlined" label={s} />)}
              {file.sheets.length > 6 && <Chip size="small" variant="outlined" label={`+${file.sheets.length - 6}`} />}
            </Stack>
            {file.warnings.map((w) => <Alert key={w} severity="info" variant="outlined" sx={{ py: 0 }}>{w}</Alert>)}
          </Stack>
        )}

        {multi && extraFiles.length > 0 && (
          <Stack mt={1.5} gap={1} data-testid={`extra-files-${tid}`}>
            {extraFiles.map((f) => (
              <Stack key={f.file_id} direction="row" gap={1.5} alignItems="center"
                sx={{ borderTop: '1px solid', borderColor: 'divider', pt: 1 }}>
                <DescriptionIcon color="success" />
                <Box minWidth={0} flexGrow={1}>
                  <Typography fontWeight={600} noWrap title={f.filename}>{f.filename}</Typography>
                  <Typography variant="caption" color="text.secondary">
                    {formatBytes(f.size)} · {f.sheets.length} sheet{f.sheets.length === 1 ? '' : 's'}
                  </Typography>
                </Box>
                <Button
                  size="small"
                  color="inherit"
                  onClick={() => {
                    api.removeUpload(f.file_id).catch(() => undefined);
                    onRemoveExtra?.(f);
                  }}
                >
                  Remove
                </Button>
              </Stack>
            ))}
            <Typography variant="caption" color="text.secondary">
              {extraFiles.length + (file ? 1 : 0)} team rosters will be analysed together.
            </Typography>
          </Stack>
        )}
      </CardContent>
    </Card>
  );
}
