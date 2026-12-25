import { ItemCategory } from "./item";

// Served by GET /meta/layering (backend common/layering.py is the source).
export interface SubcategoryInfo {
  category: ItemCategory;
  slot: string;
  role: string;
  label: string;
  tucked_default: boolean;
  band: number | null;
  family: string; // root type of a variant ("turtleneck" -> "sweater"); itself for a root
  length: number | null; // hem: 0 waist, 1 hip, 2 crotch, 3 knee, 4 ankle (< 0: cropped)
  words: string; // other names, for searching
}

export interface LayeringMeta {
  format: number;
  subcategories: Record<string, SubcategoryInfo>;
  bands: Record<string, number>;
  tucked_band: number;
  into_shoes_band: number;
}
