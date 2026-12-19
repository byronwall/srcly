// One const copies the object before the mutable binding moves.
const first = { a: 0, b: 0, c: 0 };
const other = { a: 0, b: 0, c: 0 };
let picked = first;
const saved = picked;
picked = other;

export function writeSaved() {
  saved.a++;
  saved.b++;
  saved.c++;
}

export function writeOther() {
  picked.a++;
  picked.b++;
  picked.c++;
}

export function writeFirst() {
  first.a++;
  first.b++;
  first.c++;
}

class Inner {
  count = 0;
}

export class Outer {
  inner = new Inner();
  ready = false;
  size = 0;

  direct() {
    this.inner.count++;
    this.ready = true;
    this.size++;
  }

  indirect() {
    const inner = this.inner;
    inner.count++;
    this.ready = false;
    this.size--;
  }
}
