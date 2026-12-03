export const bottles = [
  {
    id: "B01",
    name: "Kondrauer",
    detail: "Prickelnd · 0.7 L · Glass",
    color: "#738b66",
    label: "#edeadd",
    cap: "#8b9581",
  },
  {
    id: "B02",
    name: "Stephanie Brunnen",
    detail: "Labertaler · Mild · Glass",
    color: "#8ba48b",
    label: "#e7e0b2",
    cap: "#baae78",
  },
  {
    id: "B03",
    name: "Stephanie Brunnen",
    detail: "Labertaler · Medium · PET",
    color: "#b8ccc1",
    label: "#efe7d2",
    cap: "#b54e45",
  },
  {
    id: "B04",
    name: "Staatl. Fachingen",
    detail: "Medium · 0.75 L · Glass",
    color: "#6d9473",
    label: "#efece0",
    cap: "#a9aba0",
  },
];
// Legacy fixed views (first protocol). Kept so older sessions still work.
export const shots = [
  [
    "A",
    "Straight ahead",
    "Keep the camera upright, facing the front label. Include the cap and base with space around the bottle.",
    "Eye level",
  ],
  [
    "B",
    "A little above",
    "Raise the camera about 25–30° above the bottle centre. Point down gently. Keep the whole bottle in view.",
    "Above · 25–30°",
  ],
  [
    "C",
    "Above and to the side",
    "Move a little to the right and raise the camera. Include the whole bottle and keep the original label on.",
    "Above + right",
  ],
  [
    "D",
    "A higher view",
    "Raise the camera about 40–45°. Look down at the bottle, keeping the cap and base visible.",
    "Above · 40–45°",
  ],
  [
    "A2",
    "Step back slightly",
    "Use the straight-on view. Step back so the bottle occupies about 65% of the image height. Do not use digital zoom.",
    "Front · farther",
  ],
  [
    "A3",
    "A closer view",
    "Move closer so the whole bottle fills about 85% of the image height. Leave a clear margin around the cap and base.",
    "Front · closer",
  ],
  [
    "B2",
    "Above from the other side",
    "Use a gently elevated view from the left. Keep the complete bottle visible.",
    "Above + left",
  ],
  [
    "C2",
    "A small side angle",
    "Move slightly left from the front view. Keep the bottle upright and the label intact.",
    "Front + left",
  ],
  [
    "D2",
    "Higher and farther",
    "Use the higher view and step back slightly. Leave space around the entire bottle.",
    "High · farther",
  ],
  [
    "A4",
    "A small framing variation",
    "Use the straight-on view and place the bottle slightly off centre. Keep it fully visible and sharp.",
    "Front · off centre",
  ],
];
// Protocol 2: copy the professor's validation photos. One weighed fill, many
// different spots in the creative space, the bottle turned every way.
export const PROTOCOL = 2;
export const spots = [
  "Desk",
  "Table",
  "Window sill",
  "Chair",
  "Shelf",
  "Floor / carpet",
  "Box / crate",
  "Near plants",
  "In hand",
  "Other",
];
export const tagOptions = {
  facing: [
    ["front", "Front label"],
    ["side", "Side"],
    ["back", "Back label"],
  ],
  camHeight: [
    ["low", "Low"],
    ["eye", "Bottle height"],
    ["high", "From above"],
  ],
  distance: [
    ["near", "Close"],
    ["mid", "Medium"],
    ["far", "Far"],
  ],
};
// A rotating shot plan. Each photo of a fill gets the next prompt, and each fill
// starts at a different point, so every combination appears across the dataset.
export const plan = [
  {
    facing: "front",
    camHeight: "eye",
    distance: "mid",
    text: "Pick a new spot. Front label towards you. Phone at bottle height.",
  },
  {
    facing: "back",
    camHeight: "eye",
    distance: "mid",
    same: true,
    text: "Same spot. Turn the bottle so the back label faces you.",
  },
  {
    facing: "side",
    camHeight: "high",
    distance: "mid",
    text: "New spot. Side view. Hold the phone a little above and look down.",
  },
  {
    facing: "front",
    camHeight: "low",
    distance: "near",
    text: "New spot. Close up: the bottle fills most of the frame height. Phone low.",
  },
  {
    spot: "In hand",
    facing: "side",
    camHeight: "eye",
    distance: "mid",
    text: "Hold the bottle upright in your hand. Keep the water still.",
  },
  {
    facing: "back",
    camHeight: "eye",
    distance: "far",
    text: "New spot, ideally by a window. Step back: bottle about 40% of the frame height.",
  },
  {
    facing: "side",
    camHeight: "high",
    distance: "far",
    text: "New spot. Phone high, looking down steeply. Whole bottle visible.",
  },
  {
    facing: "front",
    camHeight: "eye",
    distance: "near",
    text: "New spot. Turn the bottle a quarter turn, then shoot from slightly off centre.",
  },
];
export const planFor = (fill, photo) => plan[(photo + fill * 3) % plan.length];
// ---------- Random reference shots ----------
// The spots drawn in the reference picture. Values match the spot tags above.
export const refSpots = [
  "Table",
  "Floor / carpet",
  "Shelf",
  "Window sill",
  "Chair",
  "In hand",
];
export const comboKey = (c) =>
  [c.facing, c.camHeight, c.distance, c.spot].join("|");
// Every combination of label side × camera height × distance × spot (162).
export const allCombos = () =>
  tagOptions.facing.flatMap(([facing]) =>
    tagOptions.camHeight.flatMap(([camHeight]) =>
      tagOptions.distance.flatMap(([distance]) =>
        refSpots.map((spot) => ({ facing, camHeight, distance, spot })),
      ),
    ),
  );
// Small seeded random generator, so the same shot keeps the same picture
// across re-renders and reloads, until a photo is saved or you ask for another.
export function seededRandom(text) {
  let h = 1779033703 ^ text.length;
  for (let i = 0; i < text.length; i++) {
    h = Math.imul(h ^ text.charCodeAt(i), 3432918353);
    h = (h << 13) | (h >>> 19);
  }
  let a = h >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const optionLabel = (kind, v) =>
  tagOptions[kind].find(([x]) => x === v)?.[1] || v;
export function shotWords(c) {
  return [
    c.spot,
    optionLabel("facing", c.facing),
    optionLabel("camHeight", c.camHeight),
    `${optionLabel("distance", c.distance)} distance`,
  ].join(" · ");
}
export function shotText(c) {
  const where =
    c.spot === "In hand"
      ? "Hold the bottle upright in your hand and keep the water still."
      : c.spot === "Floor / carpet"
        ? "Put the bottle on the floor or carpet."
        : `Put the bottle on the ${c.spot.toLowerCase()}.`;
  const side = {
    front: "Turn the front label to the camera.",
    side: "Turn it so the label is at the edge and you see the side.",
    back: "Turn the back label to the camera.",
  }[c.facing];
  const height = {
    low: "Phone low, near the surface, looking slightly up.",
    eye: "Phone at bottle height.",
    high: "Phone above the bottle, looking down.",
  }[c.camHeight];
  const dist = {
    near: "Close: the bottle fills most of the frame height.",
    mid: "Medium: the bottle fills about two thirds of the frame.",
    far: "Far: the bottle fills about a third of the frame.",
  }[c.distance];
  return `${where} ${side} ${height} ${dist}`;
}
// Pick a random combination for the next photo.
// Never repeats a combination already used in this fill. Avoids combinations
// used in recent fills of the same bottle, and moves to a new spot until the
// fill has four different spots. Falls back step by step if nothing is left.
export function pickShot({ seed, inFill = [], recent = [] }) {
  const rand = seededRandom(seed),
    all = allCombos(),
    used = new Set(inFill.map(comboKey)),
    old = new Set(recent.map(comboKey)),
    spotsUsed = new Set(inFill.map((c) => c.spot)),
    free = all.filter((c) => !used.has(comboKey(c))),
    pool = free.length ? free : all,
    fresh = pool.filter((c) => !old.has(comboKey(c))),
    base = fresh.length ? fresh : pool,
    newSpot =
      spotsUsed.size < 4 ? base.filter((c) => !spotsUsed.has(c.spot)) : [],
    tier = newSpot.length ? newSpot : base,
    c = tier[Math.floor(rand() * tier.length)];
  return { ...c, text: shotText(c), words: shotWords(c) };
}
// Ten equal bins from empty to the full reference, for coverage.
export const BINS = 10;
export function binOf(massG, reference) {
  if (!(reference > 0)) return 0;
  return Math.max(
    0,
    Math.min(BINS - 1, Math.floor((massG / reference) * BINS)),
  );
}
export function coverage(fills, reference) {
  const c = Array(BINS).fill(0);
  for (const f of fills) c[binOf(f.mass, reference)]++;
  return c;
}
// Suggest the next pour. Choose the least-covered tenth of the range (ties at
// random), then a random amount inside it, so masses are spread evenly and are
// never stuck on round 10% steps. The real balance reading is the label.
// Suggest the next fill amount: aim at the biggest gaps between the fills you
// already have, and never suggest within NEAR_G of an existing fill if any other
// amount is still free. Random among the best candidates, rounded to 5 g.
// fills: fills of this bottle in this split (decides where the gaps are).
// avoid: all fills of this bottle in any split (amounts not to repeat).
export const NEAR_G = 10;
// Weak spots, measured on 26 Nov: nearly empty and nearly full bottles have the
// largest errors. Gaps there count double, so new fills land there about twice as
// densely as in the middle, until those zones are as well covered.
export const FOCUS_WEIGHT = 2;
export const weakZone = (g, reference) =>
  g <= Math.max(100, 0.15 * reference)
    ? "empty"
    : g >= 0.85 * reference
      ? "full"
      : null;
// Fills wanted per bottle in each weak zone (training split), and the bottle the
// model finds hardest (PET).
export const zoneGoal = { empty: 10, full: 8 };
export const PRIORITY_BOTTLES = ["B03"];
export function zoneCounts(fills, reference) {
  const c = { empty: 0, full: 0 };
  for (const f of fills) {
    const z = weakZone(f.mass, reference);
    if (z) c[z]++;
  }
  return c;
}
export function suggestTarget(
  reference,
  fills,
  rand = Math.random,
  avoid = [],
) {
  // Whole grams: varied, natural amounts instead of round 5 g steps.
  const top = Math.max(5, Math.round(reference)),
    have = fills.map((f) => f.mass).filter(Number.isFinite),
    taken = [...have, ...avoid.map((f) => f.mass).filter(Number.isFinite)],
    candidates = [];
  for (let g = 0; g <= top; g++) candidates.push(g);
  const gapTo = (g) =>
      have.length ? Math.min(...have.map((m) => Math.abs(g - m))) : Infinity,
    score = (g) => gapTo(g) * (weakZone(g, reference) ? FOCUS_WEIGHT : 1),
    free = candidates.filter((g) =>
      taken.every((m) => Math.abs(g - m) >= NEAR_G),
    ),
    pool = free.length ? free : candidates,
    best = Math.max(...pool.map(score)),
    // Everything at least 75% as good as the best spot.
    good =
      best === Infinity ? pool : pool.filter((g) => score(g) >= best * 0.75);
  return good[Math.floor(rand() * good.length)];
}
// Which phone took a photo. New photos record it; for older ones the camera's
// pixel size tells: iPhone 3024 x 4032, the team's Android 3072 x 4096.
export function deviceOf(p) {
  if (p.device) return p.device;
  const a = Math.max(p.width || 0, p.height || 0),
    b = Math.min(p.width || 0, p.height || 0);
  if (a === 4032 && b === 3024) return "iPhone";
  if (a === 4096 && b === 3072) return "Android";
  return "other";
}
export const deviceFromUA = (ua = "") =>
  /iPhone|iPad|iPod/i.test(ua)
    ? "iPhone"
    : /Android/i.test(ua)
      ? "Android"
      : "other";
export const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
export const mass = (s) => {
  if (String(s).trim() === "") throw Error("Enter the balance reading.");
  const n = Number(String(s).replace(",", "."));
  if (!Number.isFinite(n) || n < 0)
    throw Error("Enter a valid mass in grams, for example 224.7.");
  return n;
};
export const grams = (n) =>
  Number(n).toLocaleString(undefined, { maximumFractionDigits: 3 });
// Photos to take of each fill. More are allowed.
export const countShots = (r) =>
  r.protocol === PROTOCOL
    ? r.split === "train"
      ? 10
      : 4
    : r.split === "train"
      ? 10
      : 5;
// Measured fills to aim for per bottle and split.
export const fillGoal = { train: 60, validation: 12, holdout: 12 };
const pad = (n) => String(n).padStart(2, "0");
const fillTag = (r, l) => (r.protocol === PROTOCOL ? "F" : "L") + pad(l);
const shotTag = (r, s) =>
  r.protocol === PROTOCOL ? "P" + pad(s + 1) : `${shots[s][0]}_${pad(s + 1)}`;
export const token = (s) => {
  if (!/^[A-Za-z0-9_-]{1,24}$/.test(s))
    throw Error("Use 1–24 letters, numbers, underscores or hyphens for IDs.");
  return s;
};
export const photoName = (r, l, s) =>
  `${r.bottle}_${r.instance}_${r.session}_${r.id.slice(0, 8)}_${fillTag(r, l)}_${shotTag(r, s)}.jpg`;
export const photoPath = (r, l, s) =>
  `images/${r.bottle}/${r.instance}/${r.session}_${r.id.slice(0, 8)}/${fillTag(r, l)}/${photoName(r, l, s)}`;
export const fillFolder = fillTag;
export function checkRun(r, runs) {
  token(r.instance);
  token(r.session);
  token(r.setup);
  if (
    !bottles.some((b) => b.id === r.bottle) ||
    !["train", "validation", "holdout"].includes(r.split)
  )
    throw Error("Choose a valid bottle and split.");
  if (r.reference <= 0 || r.resolution <= 0)
    throw Error(
      "Reference water mass and scale step must be greater than zero.",
    );
  if (!String(r.lighting || "").trim()) throw Error("Choose the lighting.");
  if (runs.some((x) => x.setup === r.setup && x.split !== r.split))
    throw Error(
      "This setup ID belongs to another split. Use an independently photographed setup for validation or holdout.",
    );
  if (
    runs.some(
      (x) =>
        x.bottle === r.bottle &&
        x.instance === r.instance &&
        Math.abs(x.reference - r.reference) > r.resolution,
    )
  )
    throw Error(
      "Use the same full-reference water mass for this physical bottle.",
    );
}
export function waterMass(r, level, gross) {
  const n = Math.round((gross - r.tare) * 1e6) / 1e6;
  if (n < 0)
    throw Error("Filled mass cannot be below the empty bottle + cap mass.");
  if (n > r.reference * 1.15)
    throw Error(
      "This is more than 115% of the full reference. Check the balance reading.",
    );
  if (r.protocol !== PROTOCOL && level === 0 && n > r.resolution)
    throw Error("Level 0 should be empty, within one scale step.");
  return n;
}
export function csv(rows) {
  const fields = [
    "filename",
    "relative_path",
    "bottle_id",
    "instance_id",
    "session_id",
    "setup_id",
    "split",
    "level_index",
    "fill_id",
    "target_percent",
    "target_water_g",
    "water_mass_g",
    "gross_mass_g",
    "tare_g",
    "reference_water_g",
    "scale_resolution_g",
    "view",
    "spot",
    "label_facing",
    "device",
    "camera_height",
    "distance",
    "visibility",
    "background",
    "lighting",
    "width",
    "height",
    "bytes",
    "taken_at",
    "photo_id",
    "protocol",
  ];
  return [
    fields.join(","),
    ...rows.map((r) =>
      fields
        .map((k) => '"' + String(r[k] ?? "").replaceAll('"', '""') + '"')
        .join(","),
    ),
  ].join("\r\n");
}
export function labelFor(p, r) {
  const v2 = r.protocol === PROTOCOL,
    target =
      p.target ?? r.fills?.[p.level]?.target ?? (r.reference * p.level) / 10;
  return {
    filename: p.name,
    relative_path: p.path,
    bottle_id: r.bottle,
    instance_id: r.instance,
    session_id: r.session + "_" + r.id.slice(0, 8),
    setup_id: r.setup,
    split: r.split,
    level_index: p.level,
    fill_id: `${r.bottle}_${r.instance}_${r.session}_${r.id.slice(0, 8)}_${fillTag(r, p.level)}`,
    target_percent: v2
      ? Math.round((target / r.reference) * 1000) / 10
      : p.level * 10,
    target_water_g: target,
    water_mass_g: p.mass,
    gross_mass_g: p.gross,
    // The fill's reading (differs only for a retake labelled with a refill weight).
    fill_gross_mass_g: r.fills?.[p.level]?.gross ?? p.gross,
    fill_water_mass_g: r.fills?.[p.level]?.mass ?? p.mass,
    tare_g: r.tare,
    reference_water_g: r.reference,
    scale_resolution_g: r.resolution,
    view: v2
      ? `${p.facing || ""}/${p.camHeight || ""}/${p.distance || ""}`
      : shots[p.shot]?.[0],
    spot: p.spot || "",
    label_facing: p.facing || "",
    device: deviceOf(p),
    camera_height: p.camHeight || "",
    distance: p.distance || "",
    visibility: p.visibility,
    background: r.background,
    lighting: r.lighting,
    width: p.width,
    height: p.height,
    bytes: p.blob.size,
    taken_at: p.takenAt,
    photo_id: p.id,
    protocol: r.protocol || 1,
  };
}

// Stops for one paused video: at each stop the bottle stands still at one spot
// with one label side to the camera, and the phone sweeps heights and distances.
// Stops go to the spot × label-side pairs this bottle has least of so far.
export function videoStops({ seed, used = [], n = 4 }) {
  const rand = seededRandom(String(seed)),
    places = refSpots.filter((x) => x !== "In hand"), // hands stay out of videos
    count = new Map();
  for (const u of used)
    if (u?.spot && u?.facing)
      count.set(
        u.spot + "|" + u.facing,
        (count.get(u.spot + "|" + u.facing) || 0) + 1,
      );
  const out = [];
  for (let k = 0; k < Math.min(n, places.length); k++) {
    const sides = new Set(out.map((o) => o.facing)),
      pairs = places
        .filter((spot) => !out.some((o) => o.spot === spot))
        .flatMap((spot) =>
          tagOptions.facing.map(([facing]) => ({
            spot,
            facing,
            // fewest so far first; a label side not used in this video yet wins ties
            score:
              (count.get(spot + "|" + facing) || 0) * 10 +
              (sides.has(facing) && sides.size < 3 ? 5 : 0) +
              rand(),
          })),
        )
        .sort((a, b) => a.score - b.score);
    const { spot, facing } = pairs[0];
    out.push({
      spot,
      facing,
      done: count.get(spot + "|" + facing) || 0,
      words: `${spot} · ${optionLabel("facing", facing)}`,
    });
  }
  return out;
}
// Videos of a fill (protocol 2): kept as the original camera file, never decoded or
// shrunk in the browser. Frames are picked later by a script on a computer.
const videoExt = (file) => {
  const fromName = String(file?.name || "").match(/\.([a-z0-9]{2,4})$/i)?.[1];
  if (fromName) return fromName.toLowerCase();
  const t = String(file?.type || "");
  return t.includes("quicktime") ? "mov" : t.includes("webm") ? "webm" : "mp4";
};
export const videoName = (r, l, n, file) =>
  `${r.bottle}_${r.instance}_${r.session}_${r.id.slice(0, 8)}_${fillTag(r, l)}_V${pad(n + 1)}.${videoExt(file)}`;
export const videoPath = (r, l, n, file) =>
  `videos/${r.bottle}/${r.instance}/${r.session}_${r.id.slice(0, 8)}/${fillTag(r, l)}/${videoName(r, l, n, file)}`;
export function labelForVideo(v, r) {
  return {
    kind: "video",
    filename: v.name,
    relative_path: v.path,
    video_id: v.id,
    bottle_id: r.bottle,
    instance_id: r.instance,
    session_id: r.session + "_" + r.id.slice(0, 8),
    setup_id: r.setup,
    split: r.split,
    level_index: v.level,
    fill_id: `${r.bottle}_${r.instance}_${r.session}_${r.id.slice(0, 8)}_${fillTag(r, v.level)}`,
    water_mass_g: v.mass,
    gross_mass_g: v.gross,
    target_water_g: v.target ?? null,
    tare_g: r.tare,
    reference_water_g: r.reference,
    scale_resolution_g: r.resolution,
    device: v.device || "other",
    mime: v.blob?.type || "",
    bytes: v.blob?.size ?? null,
    width: v.width ?? null,
    height: v.height ?? null,
    duration_s: v.duration ?? null,
    background: r.background,
    lighting: r.lighting,
    taken_at: v.takenAt,
    // Stops filmed in this video, in order. With pauses, segment k = stop k.
    stops: (v.stops || []).map(({ spot, facing }) => ({ spot, facing })),
    protocol: r.protocol || 1,
  };
}

export function uuid() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const a = crypto.getRandomValues(new Uint8Array(16));
  a[6] = (a[6] & 15) | 64;
  a[8] = (a[8] & 63) | 128;
  const h = [...a].map((n) => n.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}
