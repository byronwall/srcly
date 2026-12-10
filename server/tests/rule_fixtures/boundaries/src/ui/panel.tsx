import { useState } from "react";

export interface Panel {
  title: string;
}

export const render = () => useState(0);
