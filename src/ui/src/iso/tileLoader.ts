const ORTHO_SHAPES = [
  "o_cap_N",
  "o_cap_S",
  "o_cap_E",
  "o_cap_W",
  "o_NS",
  "o_EW",
  "o_NE",
  "o_NW",
  "o_SE",
  "o_SW",
  "o_NSE",
  "o_NSW",
  "o_NEW",
  "o_SEW",
  "o_NSEW",
] as const;

const V_BLEEDS = ["N_left", "N_right", "S_left", "S_right"] as const;
const H_BLEEDS = ["E_top", "E_bot", "W_top", "W_bot"] as const;

const DIAG_SHAPES = [
  "cap_NE",
  "cap_SE",
  "cap_SW",
  "cap_NW",
  "NE_SW",
  "NW_SE",
  "corner_NE_SE",
  "corner_SE_SW",
  "corner_SW_NW",
  "corner_NW_NE",
  "T_noNW",
  "T_noNE",
  "T_noSE",
  "T_noSW",
  "cross",
] as const;

const DIAG_VARIANTS = [0, 1, 2, 3, 4, 5, 6, 7] as const;

const STRAIGHT_VARIANTS = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11] as const;

const ROAD_TILE_NAMES = [
  ...ORTHO_SHAPES.map((s) => `oroad_ribbon_${s}`),
  ...STRAIGHT_VARIANTS.flatMap((v) => [`oroad_ribbon_o_NS_${v}`, `oroad_ribbon_o_EW_${v}`]),
  ...V_BLEEDS.map((c) => `vbleed_ribbon_${c}`),
  ...H_BLEEDS.map((c) => `hbleed_ribbon_${c}`),
  ...DIAG_SHAPES.map((s) => `droad_ribbon_${s}`),
  ...DIAG_VARIANTS.flatMap((v) => [`droad_ribbon_NE_SW_${v}`, `droad_ribbon_NW_SE_${v}`]),
];

const STATIC_NAMES = [
  "grass_0",
  "grass_1",
  "grass_2",
  "grass_3",
  "grass_4",
  "grass_5",
  "pond_0",
  "overlay_start",
  "overlay_fork_sign",
  "overlay_goal",
  "edge_N",
  "edge_S",
  "edge_W",
  "edge_E",
  "corner_NW",
  "corner_NE",
  "corner_SW",
  "corner_SE",
  "prop_pine_0",
  "prop_pine_1",
  "prop_bush",
  "prop_tall_grass",
  "prop_lamp",
  "prop_cottage_modest",
  "prop_chalet",
  "prop_house_blue",
  "prop_cow_0",
  "prop_cow_1",
  "prop_sheep_0",
  "prop_sheep_1",
  "prop_fox_0",
  "prop_cat_0",
  "alexia_SE_0",
  "alexia_SE_1",
  "alexia_SW_0",
  "alexia_SW_1",
  "alexia_NE_0",
  "alexia_NE_1",
  "alexia_NW_0",
  "alexia_NW_1",
] as const;

const TILE_NAMES = [...STATIC_NAMES, ...ROAD_TILE_NAMES];

export type TileAtlas = Record<string, HTMLImageElement>;
export type WorldTheme = "ubs" | "alpine";

export async function loadTileAtlas(theme: WorldTheme = "ubs"): Promise<TileAtlas> {
  const base = theme === "ubs" ? "/tiles-ubs/2x" : "/tiles/2x";
  const entries = await Promise.all(
    TILE_NAMES.map(
      (name) =>
        new Promise<[string, HTMLImageElement]>((resolve, reject) => {
          const img = new Image();
          img.onload = () => resolve([name, img]);
          img.onerror = (err) => reject(err);
          img.src = `${base}/${name}.png`;
        })
    )
  );
  return Object.fromEntries(entries);
}
