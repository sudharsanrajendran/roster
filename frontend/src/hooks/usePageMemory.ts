import { useCallback, useSyncExternalStore } from 'react';

/**
 * State that survives switching between menu pages but not a page refresh (it lives in memory only).
 * Updates made while the page is not shown (for example a request that finishes after the user moved to
 * another menu) are kept and shown when the user comes back.
 */
const values = new Map<string, unknown>();
const listeners = new Map<string, Set<() => void>>();

function emit(key: string) {
  listeners.get(key)?.forEach((l) => l());
}

export function usePageMemory<T>(key: string, initial: T): [T, (next: T | ((cur: T) => T)) => void] {
  const subscribe = useCallback(
    (cb: () => void) => {
      let set = listeners.get(key);
      if (!set) listeners.set(key, (set = new Set()));
      set.add(cb);
      return () => set!.delete(cb);
    },
    [key],
  );
  // the first value is stored once so that the snapshot stays the same object between renders
  const value = useSyncExternalStore(subscribe, () => {
    if (!values.has(key)) values.set(key, initial);
    return values.get(key) as T;
  });
  const setValue = useCallback(
    (next: T | ((cur: T) => T)) => {
      const cur = (values.has(key) ? values.get(key) : initial) as T;
      const v = typeof next === 'function' ? (next as (c: T) => T)(cur) : next;
      if (Object.is(v, cur)) return;
      values.set(key, v);
      emit(key);
    },
    // `initial` is only the first value; later renders must not change the setter
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [key],
  );
  return [value, setValue];
}
