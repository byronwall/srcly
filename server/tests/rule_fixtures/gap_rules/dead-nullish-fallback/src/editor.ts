// A plugin host: plugins add their storage through module augmentation (holes.ts).
export interface Storage {
  core: { ready: boolean };
}
export declare const editor: { storage: Storage };
