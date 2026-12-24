type MouseHandler = (event: MouseEvent) => void;
type KeyHandler = (event: KeyboardEvent) => void;
declare global {
  namespace JSX {
    type Element = object | string | number | boolean | null | undefined;
    interface ElementChildrenAttribute {
      children: object;
    }
    interface IntrinsicElements {
      [tag: string]: { children?: unknown; class?: string; title?: string; disabled?: boolean; "aria-label"?: string; onClick?: MouseHandler; onDblClick?: MouseHandler; onContextMenu?: MouseHandler; onKeyDown?: KeyHandler };
    }
  }
}
export declare function createSignal<T>(value: T): [() => T, (next: T | ((previous: T) => T)) => T];
export declare function create<T>(build: (set: (next: Partial<T> | ((state: T) => Partial<T>)) => void) => T): <S>(select: (state: T) => S) => S;
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export declare const Untyped: any;
export declare function useReducer<S, A>(reduce: (state: S, action: A) => S, state: S): [S, (action: A) => void];
export declare function useRef<T>(value: T): { current: T };
