import { Navigate, Route, Routes } from 'react-router-dom';
import AppLayout from './components/AppLayout';
import AutomationPage from './pages/AutomationPage';
import DashboardPage from './pages/DashboardPage';
import UploadPage from './pages/UploadPage';
import AnalysisPage from './pages/AnalysisPage';
import MatchingPage from './pages/MatchingPage';
import PreviewPage from './pages/PreviewPage';
import ShiftMappingPage from './pages/ShiftMappingPage';
import HistoryPage from './pages/HistoryPage';
import SettingsPage from './pages/SettingsPage';

export default function App() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<AutomationPage />} />
        <Route path="overview" element={<DashboardPage />} />
        <Route path="upload" element={<UploadPage />} />
        <Route path="analysis" element={<AnalysisPage />} />
        <Route path="matching" element={<MatchingPage />} />
        <Route path="preview" element={<PreviewPage />} />
        <Route path="shift-mapping" element={<ShiftMappingPage />} />
        <Route path="history" element={<HistoryPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
