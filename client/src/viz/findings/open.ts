import { go } from "../../navigation/store";
import { scanStore } from "../../state/scanStore";
import { relativeToRoot } from "../../utils/scanProgress";

/** Open the Findings view at a file or folder of the scan (an absolute scan path), closing the code view. */
export function openFindings(path: string) {
  const at = relativeToRoot(path, String(scanStore.data()?.path ?? ""));
  go({ view: "findings", at: at === "." ? "" : at, code: undefined });
}
