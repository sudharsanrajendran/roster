import axios, { AxiosError } from 'axios';
import type {
  Analysis,
  ApiErrorBody,
  AutoRunResponse,
  EmployeeMapping,
  Health,
  HistoryResponse,
  MatchResponse,
  NextMonthFile,
  PreviewResponse,
  ProcessResult,
  RosterDataOverride,
  SettingsResponse,
  ShiftCodeRow,
  SheetOverride,
  UploadKind,
  UploadedFile,
} from '../types';
import { authEnabled, getAccessToken } from './auth';

const http = axios.create({ baseURL: import.meta.env.VITE_API_URL ?? '', timeout: 120_000 });

// With sign-in configured, every API call carries the user's access token.
if (authEnabled) {
  http.interceptors.request.use(async (config) => {
    config.headers.Authorization = `Bearer ${await getAccessToken()}`;
    return config;
  });
}

/** Human readable message (+ details) from any failed request. */
export function errorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const e = err as AxiosError<ApiErrorBody>;
    if (e.response?.data?.message) {
      const d = e.response.data.details;
      return d && d.length ? `${e.response.data.message} ${d.join(' • ')}` : e.response.data.message;
    }
    if (e.code === 'ERR_NETWORK') return 'Cannot reach the backend API. Is the FastAPI server running on port 8000?';
    if (e.code === 'ECONNABORTED') return 'The request timed out.';
    return e.message;
  }
  return err instanceof Error ? err.message : 'Unexpected error';
}

export function errorStatus(err: unknown): number | undefined {
  return axios.isAxiosError(err) ? err.response?.status : undefined;
}

export interface Inputs {
  roster_file_id: string;
  roster_data_file_id: string;
  /** every team roster processed together (the first one is roster_file_id) */
  roster_file_ids?: string[];
  roster_mapping?: Record<string, SheetOverride>;
  rosterdata_mapping?: RosterDataOverride;
}
export interface MatchInputs extends Inputs {
  manual_matches?: Record<string, string>;
}
export interface PreviewInputs extends MatchInputs {
  selected_keys?: string[] | null;
  allow_row_insertion: boolean;
}
export interface ProcessInputs extends PreviewInputs {
  approved: boolean;
  plan_hash: string;
}

export const api = {
  async upload(kind: UploadKind, file: File, onProgress?: (pct: number) => void): Promise<UploadedFile> {
    const form = new FormData();
    form.append('file', file);
    const path = kind === 'shift_roster' ? '/api/upload/shift-roster' : '/api/upload/roster-data';
    const { data } = await http.post<UploadedFile>(path, form, {
      onUploadProgress: (e) => onProgress?.(e.total ? Math.round((e.loaded / e.total) * 100) : 0),
    });
    return data;
  },
  async removeUpload(fileId: string): Promise<void> {
    await http.delete(`/api/upload/${fileId}`);
  },
  async analyze(body: Inputs, signal?: AbortSignal): Promise<Analysis> {
    return (await http.post<Analysis>('/api/analyze', body, { signal })).data;
  },
  async match(body: MatchInputs, signal?: AbortSignal): Promise<MatchResponse> {
    return (await http.post<MatchResponse>('/api/match-employees', body, { signal })).data;
  },
  async preview(body: PreviewInputs, signal?: AbortSignal): Promise<PreviewResponse> {
    return (await http.post<PreviewResponse>('/api/preview', body, { signal })).data;
  },
  /** One click: detect, match, build ranges, dry-run and validate (no final file is written). */
  async autoRun(body: MatchInputs & { allow_row_insertion?: boolean | null }, signal?: AbortSignal): Promise<AutoRunResponse> {
    return (await http.post<AutoRunResponse>('/api/auto-run', body, { signal, timeout: 300_000 })).data;
  },
  async employeeMappings(): Promise<EmployeeMapping[]> {
    return (await http.get<{ items: EmployeeMapping[] }>('/api/employee-mappings')).data.items;
  },
  async saveEmployeeMapping(body: { roster_name: string; employee_no: string | null; employee_name: string }): Promise<EmployeeMapping> {
    return (await http.post<EmployeeMapping>('/api/employee-mappings', body)).data;
  },
  async updateEmployeeMapping(
    id: string,
    body: { roster_name?: string; employee_no?: string | null; employee_name?: string },
  ): Promise<EmployeeMapping> {
    return (await http.put<EmployeeMapping>(`/api/employee-mappings/${encodeURIComponent(id)}`, body)).data;
  },
  async deleteEmployeeMapping(id: string): Promise<void> {
    await http.delete(`/api/employee-mappings/${encodeURIComponent(id)}`);
  },
  async process(body: ProcessInputs): Promise<ProcessResult> {
    return (await http.post<ProcessResult>('/api/process', body)).data;
  },
  async history(): Promise<HistoryResponse> {
    return (await http.get<HistoryResponse>('/api/history')).data;
  },
  async shiftMapping(): Promise<{ codes: ShiftCodeRow[]; types: string[] }> {
    return (await http.get('/api/shift-mapping')).data;
  },
  async saveShiftMapping(codes: ShiftCodeRow[]): Promise<{ codes: ShiftCodeRow[] }> {
    return (await http.put('/api/shift-mapping', { codes })).data;
  },
  async settings(): Promise<SettingsResponse> {
    return (await http.get<SettingsResponse>('/api/settings')).data;
  },
  async saveSettings(body: Partial<SettingsResponse['editable']>): Promise<{ editable: SettingsResponse['editable'] }> {
    return (await http.put('/api/settings', body)).data;
  },
  async cleanup(): Promise<Record<string, number>> {
    return (await http.post<Record<string, number>>('/api/maintenance/cleanup')).data;
  },
  async health(): Promise<Health> {
    return (await http.get<Health>('/api/health', { timeout: 8000 })).data;
  },
  /** Next month's shift roster: one workbook per uploaded team roster, never combined. */
  async nextMonthRoster(rosterFileIds: string[]): Promise<{ files: NextMonthFile[] }> {
    return (await http.post<{ files: NextMonthFile[] }>('/api/next-month-roster', { roster_file_ids: rosterFileIds }, { timeout: 120_000 })).data;
  },
  /** Downloads a generated workbook through the browser (errors are surfaced as messages). */
  async download(fileId: string, filename: string): Promise<void> {
    const res = await http.get(`/api/download/${fileId}`, { responseType: 'blob' });
    const url = URL.createObjectURL(res.data as Blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename || 'RosterData_Updated.xlsx';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  },
};
