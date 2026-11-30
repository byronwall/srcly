// Srcly client/src/App.tsx at 11254fc1, trimmed (TASK-0102): the Cancel guard for
// scanStore lives in the view, not the store. `scan` (the <Show when>) and
// `clientStage` together decide when Cancel shows; scanStore.cancel() itself
// accepts Starting and Loading.
import { Show } from "solid-js";
import { scanStore } from "./state/scanStore";
import { upload } from "./state/upload-store";

export function ScanPanel() {
  const { scan, clientStage, cancelling } = scanStore;
  const handleCancelScan = () => scanStore.cancel();
  return (
    <Show when={scan()} fallback={<p>Loading analysis…</p>}>
      {(snapshot) => (
        <button disabled={cancelling() || (upload.busy && upload.state.sending)} onClick={snapshot().id && !clientStage() ? handleCancelScan : undefined}>
          Cancel
        </button>
      )}
    </Show>
  );
}
