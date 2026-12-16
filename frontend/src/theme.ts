import { createTheme } from '@mui/material/styles';

/** CBTS green / white / grey theme. The green is sampled from the CBTS logo - not yet checked against
 *  the official CBTS design system values [VERIFY]. */
export const BRAND_GREEN = '#005139';
export const theme = createTheme({
  palette: {
    mode: 'light',
    primary: { main: BRAND_GREEN, dark: '#003a28', light: '#2e7a5e', contrastText: '#fff' },
    secondary: { main: '#4a5a52' },
    success: { main: '#2e8540' },
    warning: { main: '#b26a00' },
    error: { main: '#c62828' },
    info: { main: '#0277bd' },
    background: { default: '#f3f7f5', paper: '#ffffff' },
    text: { primary: '#1d2b25', secondary: '#56665e' },
    divider: '#dde6e1',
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
      styleOverrides: { root: { borderColor: '#dde6e1', boxShadow: '0 1px 2px rgba(0,40,28,0.05)' } },
    },
    MuiTableCell: {
      styleOverrides: {
        head: { backgroundColor: '#edf3f0', fontWeight: 600, color: '#2f4038', whiteSpace: 'nowrap' },
      },
    },
    MuiButton: { defaultProps: { disableElevation: true } },
    MuiChip: { styleOverrides: { root: { fontWeight: 600 } } },
  },
});
