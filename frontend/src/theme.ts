import { createTheme } from '@mui/material/styles';

/** Professional blue / white / grey theme (AWS console / Microsoft 365 admin centre inspired). */
export const theme = createTheme({
  palette: {
    mode: 'light',
    primary: { main: '#0b5cab', dark: '#08407a', light: '#3b82c8', contrastText: '#fff' },
    secondary: { main: '#475569' },
    success: { main: '#1b7f4b' },
    warning: { main: '#b26a00' },
    error: { main: '#c62828' },
    info: { main: '#0277bd' },
    background: { default: '#f3f6fa', paper: '#ffffff' },
    text: { primary: '#1f2937', secondary: '#5b6779' },
    divider: '#e2e8f0',
  },
  shape: { borderRadius: 8 },
  typography: {
    fontFamily: '"Segoe UI", "Inter", "Roboto", "Helvetica Neue", Arial, sans-serif',
    h4: { fontWeight: 600, fontSize: '1.6rem' },
    h5: { fontWeight: 600, fontSize: '1.3rem' },
    h6: { fontWeight: 600, fontSize: '1.05rem' },
    subtitle2: { fontWeight: 600 },
    button: { textTransform: 'none', fontWeight: 600 },
  },
  components: {
    MuiCard: {
      defaultProps: { variant: 'outlined' },
      styleOverrides: { root: { borderColor: '#e2e8f0', boxShadow: '0 1px 2px rgba(15,23,42,0.04)' } },
    },
    MuiTableCell: {
      styleOverrides: {
        head: { backgroundColor: '#f1f5f9', fontWeight: 600, color: '#334155', whiteSpace: 'nowrap' },
      },
    },
    MuiButton: { defaultProps: { disableElevation: true } },
    MuiChip: { styleOverrides: { root: { fontWeight: 600 } } },
  },
});
