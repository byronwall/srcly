import { Store } from "./m";
export default () => new Store().bump();
export class Single extends Store {
  static only?: Single;
  private constructor() {
    super();
    Single.only = new Store() as Single;
  }
}
