import React from 'react';
import ReactDOM from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import { CssBaseline, ThemeProvider } from '@mui/material';
import App from './App';
import { theme } from './theme';
import { WorkflowProvider } from './hooks/useWorkflow';
import AuthGate from './components/AuthGate';
import { initAuth } from './services/auth';

const root = ReactDOM.createRoot(document.getElementById('root')!);

// Sign-in (when configured) finishes before the first render; without it this resolves at once.
initAuth()
  .catch((err) => console.error('Sign-in initialisation failed', err))
  .finally(() => root.render(
  <React.StrictMode>
    <ThemeProvider theme={theme}>
      <CssBaseline />
      <AuthGate>
        <BrowserRouter>
          <WorkflowProvider>
            <App />
          </WorkflowProvider>
        </BrowserRouter>
      </AuthGate>
    </ThemeProvider>
  </React.StrictMode>,
  ));
