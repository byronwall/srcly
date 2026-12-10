// Not found: view.ts uses Model only as a type, so the build drops that import.
import { render } from "./view";

export class Model {
  show = () => render(this);
}
