// "nothing loads the core barrel": one finding with app.ts, though this import is lazy and names the file itself.
export const load = () => import("./core/index");
