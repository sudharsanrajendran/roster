import { useEffect, useState } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import {
  AppBar,
  Box,
  Chip,
  Divider,
  Drawer,
  IconButton,
  List,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  Toolbar,
  Tooltip,
  Typography,
  useMediaQuery,
} from '@mui/material';
import { useTheme } from '@mui/material/styles';
import MenuIcon from '@mui/icons-material/Menu';
import DashboardIcon from '@mui/icons-material/SpaceDashboardOutlined';
import BoltIcon from '@mui/icons-material/BoltOutlined';
import UploadIcon from '@mui/icons-material/CloudUploadOutlined';
import AnalyzeIcon from '@mui/icons-material/QueryStatsOutlined';
import MatchIcon from '@mui/icons-material/CompareArrowsOutlined';
import PreviewIcon from '@mui/icons-material/FactCheckOutlined';
import ShiftIcon from '@mui/icons-material/ScheduleOutlined';
import HistoryIcon from '@mui/icons-material/HistoryOutlined';
import SettingsIcon from '@mui/icons-material/SettingsOutlined';
import CheckCircleIcon from '@mui/icons-material/CheckCircle';
import CloudOffIcon from '@mui/icons-material/CloudOff';
import LogoutIcon from '@mui/icons-material/LogoutOutlined';
import { authEnabled, currentAccount, signOut } from '../services/auth';
import { api } from '../services/api';
import { useWorkflow } from '../hooks/useWorkflow';
import type { Health } from '../types';

const DRAWER = 252;

const NAV = [
  { to: '/', label: 'Roster Automation', icon: <BoltIcon /> },
  { to: '/overview', label: 'Dashboard', icon: <DashboardIcon /> },
  { to: '/upload', label: 'Step-by-step: Upload', icon: <UploadIcon /> },
  { to: '/analysis', label: 'Roster Analysis', icon: <AnalyzeIcon /> },
  { to: '/matching', label: 'Employee Matching', icon: <MatchIcon /> },
  { to: '/preview', label: 'Preview & Update', icon: <PreviewIcon /> },
  { to: '/shift-mapping', label: 'Shift Mapping', icon: <ShiftIcon /> },
  { to: '/history', label: 'Processing History', icon: <HistoryIcon /> },
  { to: '/settings', label: 'Settings', icon: <SettingsIcon /> },
];

function useHealth(): Health | null | undefined {
  const [health, setHealth] = useState<Health | null | undefined>(undefined);
  useEffect(() => {
    let alive = true;
    const tick = () =>
      api
        .health()
        .then((h) => alive && setHealth(h))
        .catch(() => alive && setHealth(null));
    tick();
    const id = window.setInterval(tick, 15000);
    return () => {
      alive = false;
      window.clearInterval(id);
    };
  }, []);
  return health;
}

export default function AppLayout() {
  const theme = useTheme();
  const desktop = useMediaQuery(theme.breakpoints.up('md'));
  const [open, setOpen] = useState(false);
  const location = useLocation();
  const health = useHealth();
  const { roster, rosterData } = useWorkflow();

  useEffect(() => setOpen(false), [location.pathname]);

  const drawer = (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      <Toolbar sx={{ gap: 1.2 }}>
        <Box
          sx={{
            width: 34, height: 34, borderRadius: 1.5, bgcolor: 'primary.main', color: '#fff',
            display: 'grid', placeItems: 'center', fontWeight: 700, fontSize: 14,
          }}
        >
          URA
        </Box>
        <Box>
          <Typography variant="subtitle2" lineHeight={1.2}>Roster Automation</Typography>
          <Typography variant="caption" color="text.secondary">Operations console</Typography>
        </Box>
      </Toolbar>
      <Divider />
      <List sx={{ px: 1, py: 1.5, flexGrow: 1 }}>
        {NAV.map((n) => (
          <ListItemButton
            key={n.to}
            component={NavLink}
            to={n.to}
            end={n.to === '/'}
            sx={{
              borderRadius: 1.5, mb: 0.4, color: 'text.secondary',
              '&.active': { bgcolor: 'primary.main', color: '#fff', '& .MuiListItemIcon-root': { color: '#fff' } },
              '&.active:hover': { bgcolor: 'primary.dark' },
            }}
          >
            <ListItemIcon sx={{ minWidth: 38, color: 'inherit' }}>{n.icon}</ListItemIcon>
            <ListItemText primary={n.label} primaryTypographyProps={{ fontSize: 14, fontWeight: 600 }} />
          </ListItemButton>
        ))}
      </List>
      <Divider />
      <Box sx={{ p: 2 }}>
        <Typography variant="caption" color="text.secondary">
          Only confirmed matching employees are ever modified.
        </Typography>
      </Box>
    </Box>
  );

  return (
    <Box sx={{ display: 'flex', minHeight: '100vh' }}>
      <AppBar
        position="fixed"
        color="inherit"
        elevation={0}
        sx={{ zIndex: (t) => t.zIndex.drawer + 1, borderBottom: '1px solid', borderColor: 'divider', bgcolor: '#fff' }}
      >
        <Toolbar sx={{ gap: 1.5 }}>
          {!desktop && (
            <IconButton edge="start" aria-label="Open navigation" onClick={() => setOpen(true)}>
              <MenuIcon />
            </IconButton>
          )}
          <Typography variant="h6" noWrap sx={{ flexGrow: 1, color: 'primary.dark' }}>
            Universal Roster Automation
          </Typography>
          <Box sx={{ display: { xs: 'none', sm: 'flex' }, gap: 1 }}>
            <Tooltip title={roster ? roster.filename : 'Employee shift roster not uploaded'}>
              <Chip size="small" variant={roster ? 'filled' : 'outlined'} color={roster ? 'primary' : 'default'} label="Roster" />
            </Tooltip>
            <Tooltip title={rosterData ? rosterData.filename : 'RosterData not uploaded'}>
              <Chip size="small" variant={rosterData ? 'filled' : 'outlined'} color={rosterData ? 'primary' : 'default'} label="RosterData" />
            </Tooltip>
          </Box>
          <Tooltip title={health ? `API v${health.version} · up ${Math.floor(health.uptime_seconds / 60)} min` : 'Backend not reachable'}>
            <Chip
              size="small"
              icon={health ? <CheckCircleIcon /> : <CloudOffIcon />}
              color={health === undefined ? 'default' : health ? 'success' : 'error'}
              variant="outlined"
              label={health === undefined ? 'Checking…' : health ? 'API online' : 'API offline'}
            />
          </Tooltip>
          {authEnabled && (
            <Tooltip title={currentAccount()?.username ?? ''}>
              <Chip
                size="small"
                variant="outlined"
                data-testid="signed-in-user"
                label={currentAccount()?.name ?? currentAccount()?.username ?? 'Signed in'}
                onDelete={() => void signOut()}
                deleteIcon={<LogoutIcon aria-label="Sign out" />}
              />
            </Tooltip>
          )}
        </Toolbar>
      </AppBar>

      <Drawer
        variant={desktop ? 'permanent' : 'temporary'}
        open={desktop || open}
        onClose={() => setOpen(false)}
        ModalProps={{ keepMounted: true }}
        sx={{ width: DRAWER, flexShrink: 0, '& .MuiDrawer-paper': { width: DRAWER, boxSizing: 'border-box', borderColor: 'divider' } }}
      >
        {drawer}
      </Drawer>

      <Box component="main" sx={{ flexGrow: 1, minWidth: 0, p: { xs: 2, md: 3.5 } }}>
        <Toolbar />
        <Outlet />
      </Box>
    </Box>
  );
}
