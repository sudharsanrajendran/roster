import type { ReactNode } from 'react';
import { Link as RouterLink } from 'react-router-dom';
import {
  Alert,
  AlertTitle,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  Skeleton,
  Stack,
  Typography,
} from '@mui/material';
import type { ChipProps } from '@mui/material';
import type { Issue, MatchStatus, PlanState } from '../types';

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <Stack direction={{ xs: 'column', sm: 'row' }} justifyContent="space-between" alignItems={{ sm: 'center' }} gap={2} mb={3}>
      <Box>
        <Typography variant="h5" component="h1">{title}</Typography>
        {subtitle && <Typography variant="body2" color="text.secondary" mt={0.5}>{subtitle}</Typography>}
      </Box>
      {actions && <Stack direction="row" gap={1} flexWrap="wrap" sx={{ '& .MuiButton-root': { whiteSpace: 'nowrap' } }}>{actions}</Stack>}
    </Stack>
  );
}

export function StatCard(props: {
  title: string;
  value: ReactNode;
  icon: ReactNode;
  color?: 'primary' | 'success' | 'warning' | 'error' | 'info' | 'secondary';
  caption?: string;
  loading?: boolean;
}) {
  const color = props.color ?? 'primary';
  return (
    <Card>
      <CardContent sx={{ display: 'flex', gap: 2, alignItems: 'center' }}>
        <Box
          sx={{
            width: 46, height: 46, borderRadius: 2, display: 'grid', placeItems: 'center', flexShrink: 0,
            bgcolor: `${color}.main`, color: '#fff', opacity: 0.95,
          }}
        >
          {props.icon}
        </Box>
        <Box minWidth={0}>
          <Typography variant="caption" color="text.secondary" fontWeight={600} noWrap>
            {props.title}
          </Typography>
          {props.loading ? (
            <Skeleton width={70} height={36} />
          ) : (
            <Typography variant="h5" lineHeight={1.2} noWrap>{props.value}</Typography>
          )}
          {props.caption && <Typography variant="caption" color="text.secondary" noWrap display="block">{props.caption}</Typography>}
        </Box>
      </CardContent>
    </Card>
  );
}

export function Section({ title, subtitle, actions, children }: {
  title: string; subtitle?: string; actions?: ReactNode; children: ReactNode;
}) {
  return (
    <Card sx={{ mb: 3 }}>
      <CardContent>
        <Stack direction="row" justifyContent="space-between" alignItems="flex-start" gap={2} mb={2} flexWrap="wrap">
          <Box>
            <Typography variant="h6">{title}</Typography>
            {subtitle && <Typography variant="body2" color="text.secondary">{subtitle}</Typography>}
          </Box>
          {actions}
        </Stack>
        {children}
      </CardContent>
    </Card>
  );
}

export function EmptyState({ title, text, to, action }: { title: string; text: string; to?: string; action?: string }) {
  return (
    <Card>
      <CardContent sx={{ textAlign: 'center', py: 6 }}>
        <Typography variant="h6" gutterBottom>{title}</Typography>
        <Typography color="text.secondary" mb={2}>{text}</Typography>
        {to && <Button variant="contained" component={RouterLink} to={to}>{action ?? 'Go'}</Button>}
      </CardContent>
    </Card>
  );
}

export function IssueList({ issues, title }: { issues: Issue[]; title?: string }) {
  if (!issues.length) return null;
  return (
    <Stack gap={1} mb={2}>
      {title && <Typography variant="subtitle2">{title}</Typography>}
      {issues.map((i, n) => (
        <Alert key={n} severity={i.level === 'error' ? 'error' : i.level === 'warning' ? 'warning' : 'info'} variant="outlined">
          {i.message}
        </Alert>
      ))}
    </Stack>
  );
}

export function ErrorAlert({ message, title }: { message: string | null; title?: string }) {
  if (!message) return null;
  return (
    <Alert severity="error" sx={{ mb: 2 }}>
      {title && <AlertTitle>{title}</AlertTitle>}
      {message}
    </Alert>
  );
}

const MATCH: Record<MatchStatus, { label: string; color: ChipProps['color'] }> = {
  matched: { label: 'Matched', color: 'success' },
  manual: { label: 'Matched manually', color: 'success' },
  suggested: { label: 'Confirm suggestion', color: 'warning' },
  ambiguous: { label: 'Ambiguous', color: 'warning' },
  saved: { label: 'Saved match', color: 'success' },
  general: { label: 'Not in roster - 2S', color: 'info' },
  not_found: { label: 'Not found', color: 'error' },
  ignored: { label: 'Ignored', color: 'default' },
};
export function MatchChip({ status }: { status: MatchStatus }) {
  const m = MATCH[status];
  return <Chip size="small" label={m.label} color={m.color} variant={status === 'ignored' ? 'outlined' : 'filled'} />;
}

const PLAN: Record<PlanState, { label: string; color: ChipProps['color'] }> = {
  ready: { label: 'Ready to update', color: 'success' },
  insert: { label: 'Ready – rows will be inserted', color: 'info' },
  blocked: { label: 'Needs review', color: 'error' },
};
export function PlanChip({ state }: { state: PlanState }) {
  const m = PLAN[state];
  return <Chip size="small" label={m.label} color={m.color} />;
}

const SHIFT_COLORS: Record<string, { bg: string; fg: string }> = {
  '1S': { bg: '#ffe699', fg: '#5c4600' },
  '2S': { bg: '#c6e5b3', fg: '#1d4d0f' },
  '3S': { bg: '#b4c7f0', fg: '#14305e' },
};
export function ShiftChip({ code, sx }: { code: string; sx?: object }) {
  const c = SHIFT_COLORS[code.toUpperCase()] ?? { bg: '#e2e8f0', fg: '#334155' };
  return <Chip size="small" label={code} sx={{ bgcolor: c.bg, color: c.fg, ...sx }} />;
}
