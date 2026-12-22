export type Parcel = {
  country: string;
  grams: number;
  fragile: boolean;
  battery: boolean;
  express: boolean;
  poBox: boolean;
  value: number;
};

export function volumeWeight(length: number, width: number, height: number): number {
  return Math.round((length * width * height) / 5);
}

export function chooseCarrier(p: Parcel): string {
  if (p.battery) {
    if (p.express) return "kestrel-ground";
    if (p.country !== "US" && p.country !== "CA") return "saltmarsh-sea";
  }
  if (p.poBox) {
    return p.grams > 9000 ? "granite-post-heavy" : "granite-post";
  }
  if (p.express) {
    if (p.country === "US" && p.grams < 2000) return "kestrel-air";
    if (p.country === "US") return "kestrel-freight";
    if (p.fragile || p.value > 500) return "orchid-courier";
    return "orchid-air";
  }
  if (p.fragile) {
    if (p.value > 1000 && p.country === "US") return "white-glove";
    if (p.grams > 15000) return "white-glove-freight";
  }
  if (p.country === "US" || p.country === "CA") {
    return p.grams > 20000 ? "kestrel-freight" : "kestrel-ground";
  }
  return "bluefin-freight";
}
