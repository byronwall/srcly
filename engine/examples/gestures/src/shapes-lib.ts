export const LIMIT = 10;
export const LARGE = 40;
export class Box {
  size = 1;
  grow() {
    this.size = this.next();
  }
  next() {
    return this.size + 1;
  }
  static open(id: string) {
    location.assign(`/box/${id}`);
  }
}
