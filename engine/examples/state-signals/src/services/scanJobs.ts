// Stand-ins for the services scanStore.ts imports: types and empty bodies only.
export type ScanSnapshot = { id: string; phase: "running" | "complete" | "failed" | "cancelled"; error?: string; root: string };
export type ClientStage = "loading" | "rendering";
export type FindingsInfo = { status: "running" | "done" };
export const emptySnapshot = (id: string, root: string): ScanSnapshot => ({ id, phase: "running", root });
export const startScan = async (_path: string | null, _options: { force?: boolean }): Promise<ScanSnapshot> => emptySnapshot("1", "");
export const cancelScan = async (_id: string): Promise<void> => {};
export const watchScan = (_id: string, _handlers: { onUpdate: (s: ScanSnapshot) => void; onDone: (s: ScanSnapshot) => void }) => () => {};
export const fetchScanResult = async <T>(_id: string, _window: string): Promise<T> => ({}) as T;
export const fetchScanFindings = async <T>(_id: string): Promise<T> => ({}) as T;
export const nameScanRoot = <T>(result: T): T => result;
export const defaultActivityWindow = () => "90d";
