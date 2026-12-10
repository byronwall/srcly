// Not found: the file starts loading warm-target.ts but does not wait for it.
void import("./warm-target").then(() => 0);
export const warm = 1;
