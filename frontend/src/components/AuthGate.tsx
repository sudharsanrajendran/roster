import { useState, type ReactNode } from 'react';
import { Alert, Box, Button, Card, CardContent, Stack, Typography } from '@mui/material';
import LoginIcon from '@mui/icons-material/LoginOutlined';
import { authEnabled, currentAccount, signIn } from '../services/auth';

/** Shows a sign-in screen until the user has signed in (only when sign-in is configured). */
export default function AuthGate({ children }: { children: ReactNode }) {
  const [error, setError] = useState<string | null>(null);
  if (!authEnabled || currentAccount()) return <>{children}</>;
  return (
    <Box sx={{ minHeight: '100vh', display: 'grid', placeItems: 'center', bgcolor: 'background.default', p: 2 }}>
      <Card variant="outlined" sx={{ maxWidth: 420, width: '100%' }} data-testid="sign-in-screen">
        <CardContent sx={{ p: 4 }}>
          <Stack spacing={2.5} alignItems="flex-start">
            <Typography variant="h5" color="primary.dark">Universal Roster Automation</Typography>
            <Typography color="text.secondary">Sign in with your company Microsoft account to continue.</Typography>
            {error && <Alert severity="error" sx={{ width: '100%' }}>{error}</Alert>}
            <Button
              variant="contained"
              size="large"
              startIcon={<LoginIcon />}
              onClick={() => signIn().catch((e: unknown) => setError(e instanceof Error ? e.message : 'Sign-in failed'))}
            >
              Sign in with Microsoft
            </Button>
          </Stack>
        </CardContent>
      </Card>
    </Box>
  );
}
