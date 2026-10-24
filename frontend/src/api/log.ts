export interface RequestLog {
  method: string;
  path: string;
  status: number;
  at: string;
}
const entries: RequestLog[] = [];
export function logRequest(method: string, path: string, status: number) {
  if (!import.meta.env.DEV) return;
  entries.unshift({ method, path, status, at: new Date().toISOString() });
  if (entries.length > 40) entries.pop();
}
export const requestLog = () => [...entries];
