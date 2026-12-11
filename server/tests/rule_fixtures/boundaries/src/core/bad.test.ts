// Not found: a test is not a from file, though "src/core/**" matches it and it sorts before bad.ts.
import { Button } from "../ui/button";
import { make } from "./bad";

export const check = () => make({} as never).includes(Button);
