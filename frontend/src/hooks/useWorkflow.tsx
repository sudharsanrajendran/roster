import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { api, errorMessage, errorStatus, type Inputs } from '../services/api';
import type {
  Analysis,
  MatchResponse,
  PreviewResponse,
  ProcessResult,
  RosterDataOverride,
  SheetOverride,
  UploadedFile,
  UploadKind,
} from '../types';

const STORAGE_KEY = 'noc-roster-workflow-v1';

interface Persisted {
  roster: UploadedFile | null;
  extraRosters: UploadedFile[];
  rosterData: UploadedFile | null;
  rosterOverrides: Record<string, SheetOverride>;
  rosterDataOverride: RosterDataOverride | undefined;
  manualMatches: Record<string, string>;
  allowInsertion: boolean;
}

function loadPersisted(): Persisted {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (raw) return { ...emptyPersisted(), ...(JSON.parse(raw) as Partial<Persisted>) };
  } catch {
    /* ignore corrupt storage */
  }
  return emptyPersisted();
}
const emptyPersisted = (): Persisted => ({
  roster: null,
  extraRosters: [],
  rosterData: null,
  rosterOverrides: {},
  rosterDataOverride: undefined,
  manualMatches: {},
  allowInsertion: false,
});

export interface WorkflowValue {
  roster: UploadedFile | null;
  /** further team rosters analysed together with `roster` */
  extraRosters: UploadedFile[];
  addRosters: (files: UploadedFile[]) => void;
  removeRoster: (fileId: string) => void;
  /** forget every uploaded roster (e.g. after a successful run) */
  clearRosters: () => void;
  rosterData: UploadedFile | null;
  bothUploaded: boolean;
  setFile: (kind: UploadKind, file: UploadedFile | null) => void;

  rosterOverrides: Record<string, SheetOverride>;
  setRosterOverride: (sheet: string, ov: SheetOverride | null) => void;
  rosterDataOverride: RosterDataOverride | undefined;
  setRosterDataOverride: (ov: RosterDataOverride | undefined) => void;

  analysis: Analysis | null;
  analyzing: boolean;
  analysisError: string | null;
  refreshAnalysis: () => void;

  manualMatches: Record<string, string>;
  setManualMatch: (rosterKey: string, target: string | null) => void;
  matching: MatchResponse | null;
  matchingLoading: boolean;

  selectedKeys: string[] | null;
  setSelectedKeys: (keys: string[] | null) => void;
  allowInsertion: boolean;
  setAllowInsertion: (v: boolean) => void;
  preview: PreviewResponse | null;
  previewing: boolean;
  previewError: string | null;
  refreshPreview: () => void;

  processing: boolean;
  processError: string | null;
  result: ProcessResult | null;
  approve: () => Promise<void>;
  clearResult: () => void;
  resetAll: () => void;
  historyVersion: number;
}

const Ctx = createContext<WorkflowValue | null>(null);

export function WorkflowProvider({ children }: { children: ReactNode }) {
  const initial = useMemo(loadPersisted, []);
  const [roster, setRoster] = useState<UploadedFile | null>(initial.roster);
  const [extraRosters, setExtraRosters] = useState<UploadedFile[]>(initial.extraRosters ?? []);
  const [rosterData, setRosterData] = useState<UploadedFile | null>(initial.rosterData);
  const [rosterOverrides, setRosterOverrides] = useState<Record<string, SheetOverride>>(initial.rosterOverrides);
  const [rosterDataOverride, setRosterDataOverrideState] = useState<RosterDataOverride | undefined>(
    initial.rosterDataOverride,
  );
  const [manualMatches, setManualMatches] = useState<Record<string, string>>(initial.manualMatches);
  const [allowInsertion, setAllowInsertionState] = useState<boolean>(initial.allowInsertion);

  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [analysisTick, setAnalysisTick] = useState(0);

  const [matching, setMatching] = useState<MatchResponse | null>(null);
  const [matchingLoading, setMatchingLoading] = useState(false);

  const [selectedKeys, setSelectedKeys] = useState<string[] | null>(null);
  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewTick, setPreviewTick] = useState(0);

  const [processing, setProcessing] = useState(false);
  const [processError, setProcessError] = useState<string | null>(null);
  const [result, setResult] = useState<ProcessResult | null>(null);
  const [historyVersion, setHistoryVersion] = useState(0);

  // persist what must survive a page refresh
  useEffect(() => {
    const data: Persisted = {
      roster, extraRosters, rosterData, rosterOverrides, rosterDataOverride, manualMatches, allowInsertion,
    };
    try {
      sessionStorage.setItem(STORAGE_KEY, JSON.stringify(data));
    } catch {
      /* storage unavailable */
    }
  }, [roster, extraRosters, rosterData, rosterOverrides, rosterDataOverride, manualMatches, allowInsertion]);

  const bothUploaded = !!roster && !!rosterData;

  const inputs = useCallback((): Inputs | null => {
    if (!roster || !rosterData) return null;
    return {
      roster_file_id: roster.file_id,
      roster_data_file_id: rosterData.file_id,
      roster_file_ids: extraRosters.length ? [roster.file_id, ...extraRosters.map((f) => f.file_id)] : undefined,
      roster_mapping: Object.keys(rosterOverrides).length ? rosterOverrides : undefined,
      rosterdata_mapping: rosterDataOverride,
    };
  }, [roster, extraRosters, rosterData, rosterOverrides, rosterDataOverride]);

  const dropExpiredFiles = useCallback((err: unknown) => {
    if (errorStatus(err) === 404) {
      setRoster(null);
      setRosterData(null);
      setAnalysis(null);
      return 'The uploaded files expired on the server. Please upload them again.';
    }
    return errorMessage(err);
  }, []);

  // ---- analysis: runs whenever both files (or a mapping) change -----------------------------------
  useEffect(() => {
    const body = inputs();
    setPreview(null);
    setMatching(null);
    setSelectedKeys(null);
    if (!body) {
      setAnalysis(null);
      setAnalysisError(null);
      return;
    }
    const ctl = new AbortController();
    setAnalyzing(true);
    setAnalysisError(null);
    api
      .analyze(body, ctl.signal)
      .then((a) => setAnalysis(a))
      .catch((e) => {
        if (ctl.signal.aborted) return;
        setAnalysis(null);
        setAnalysisError(dropExpiredFiles(e));
      })
      .finally(() => {
        if (!ctl.signal.aborted) setAnalyzing(false);
      });
    return () => ctl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [inputs, analysisTick]);

  // ---- matching: after the analysis, and whenever a manual match changes ------------------------------
  useEffect(() => {
    const body = inputs();
    if (!body || !analysis) return;
    const ctl = new AbortController();
    setMatchingLoading(true);
    api
      .match({ ...body, manual_matches: manualMatches }, ctl.signal)
      .then((m) => setMatching(m))
      .catch((e) => {
        if (!ctl.signal.aborted) setAnalysisError(dropExpiredFiles(e));
      })
      .finally(() => {
        if (!ctl.signal.aborted) setMatchingLoading(false);
      });
    return () => ctl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [analysis, manualMatches]);

  // ---- preview: requested explicitly by the Preview page ----------------------------------------------
  useEffect(() => {
    if (previewTick === 0) return;
    const body = inputs();
    if (!body || !analysis) return;
    const ctl = new AbortController();
    setPreviewing(true);
    setPreviewError(null);
    api
      .preview(
        { ...body, manual_matches: manualMatches, selected_keys: selectedKeys, allow_row_insertion: allowInsertion },
        ctl.signal,
      )
      .then((p) => setPreview(p))
      .catch((e) => {
        if (!ctl.signal.aborted) setPreviewError(dropExpiredFiles(e));
      })
      .finally(() => {
        if (!ctl.signal.aborted) setPreviewing(false);
      });
    return () => ctl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [previewTick, analysis, manualMatches, selectedKeys, allowInsertion]);

  const refreshPreview = useCallback(() => setPreviewTick((t) => t + 1), []);
  const refreshAnalysis = useCallback(() => setAnalysisTick((t) => t + 1), []);

  const setFile = useCallback((kind: UploadKind, file: UploadedFile | null) => {
    if (kind === 'shift_roster' && file === null) {
      // removing the first roster promotes the next team roster, if any
      setRoster(extraRosters[0] ?? null);
      setExtraRosters(extraRosters.slice(1));
    } else (kind === 'shift_roster' ? setRoster : setRosterData)(file);
    if (kind === 'shift_roster') setRosterOverrides({});
    else setRosterDataOverrideState(undefined);
    setManualMatches({});
    setResult(null);
    setProcessError(null);
  }, [extraRosters]);

  const addRosters = useCallback((files: UploadedFile[]) => {
    setExtraRosters((cur) => [...cur, ...files.filter((f) => !cur.some((c) => c.file_id === f.file_id))]);
    setManualMatches({});
    setResult(null);
    setProcessError(null);
  }, []);

  const removeRoster = useCallback((fileId: string) => {
    setExtraRosters((cur) => cur.filter((f) => f.file_id !== fileId));
    setManualMatches({});
    setResult(null);
  }, []);

  const clearRosters = useCallback(() => {
    setRoster(null);
    setExtraRosters([]);
  }, []);

  const setRosterOverride = useCallback((sheet: string, ov: SheetOverride | null) => {
    setRosterOverrides((cur) => {
      const next = { ...cur };
      if (ov) next[sheet] = ov;
      else delete next[sheet];
      return next;
    });
  }, []);

  const setManualMatch = useCallback((key: string, target: string | null) => {
    setManualMatches((cur) => {
      const next = { ...cur };
      if (target) next[key] = target;
      else delete next[key];
      return next;
    });
    setSelectedKeys(null);
  }, []);

  const resetAll = useCallback(() => {
    clearRosters();
    setRosterData(null);
    setRosterOverrides({});
    setRosterDataOverrideState(undefined);
    setManualMatches({});
    setAnalysis(null);
    setMatching(null);
    setPreview(null);
    setSelectedKeys(null);
    setResult(null);
    setProcessError(null);
    setAllowInsertionState(false);
  }, []);

  const approve = useCallback(async () => {
    const body = inputs();
    if (!body || !preview) return;
    setProcessing(true);
    setProcessError(null);
    try {
      const res = await api.process({
        ...body,
        manual_matches: manualMatches,
        selected_keys: selectedKeys,
        allow_row_insertion: allowInsertion,
        approved: true,
        plan_hash: preview.plan.plan_hash,
      });
      setResult(res);
      setHistoryVersion((v) => v + 1);
      if (res.success) {
        // the server removed the temporary uploads after a successful run
        clearRosters();
        setRosterData(null);
        setAnalysis(null);
        setMatching(null);
        setPreview(null);
        setManualMatches({});
        setRosterOverrides({});
        setRosterDataOverrideState(undefined);
        setSelectedKeys(null);
      }
    } catch (e) {
      setProcessError(errorMessage(e));
      if (errorStatus(e) === 409) refreshPreview();
    } finally {
      setProcessing(false);
    }
  }, [inputs, preview, manualMatches, selectedKeys, allowInsertion, refreshPreview]);

  const value: WorkflowValue = {
    roster,
    extraRosters,
    addRosters,
    removeRoster,
    clearRosters,
    rosterData,
    bothUploaded,
    setFile,
    rosterOverrides,
    setRosterOverride,
    rosterDataOverride,
    setRosterDataOverride: setRosterDataOverrideState,
    analysis,
    analyzing,
    analysisError,
    refreshAnalysis,
    manualMatches,
    setManualMatch,
    matching,
    matchingLoading,
    selectedKeys,
    setSelectedKeys,
    allowInsertion,
    setAllowInsertion: (v) => {
      setAllowInsertionState(v);
      setSelectedKeys(null);
    },
    preview,
    previewing,
    previewError,
    refreshPreview,
    processing,
    processError,
    result,
    approve,
    clearResult: () => setResult(null),
    resetAll,
    historyVersion,
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useWorkflow(): WorkflowValue {
  const v = useContext(Ctx);
  if (!v) throw new Error('useWorkflow must be used inside WorkflowProvider');
  return v;
}
