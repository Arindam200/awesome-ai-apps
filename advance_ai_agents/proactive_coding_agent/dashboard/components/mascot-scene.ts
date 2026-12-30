// The mascot: a real 3D model (three.js) of a chunky orange window with a pixel-art face and a
// Santa hat, plus everything you can do with it:
//   - it looks around on its own and watches the pointer
//   - click: one of ten reactions, picked at random, each with its own face and move
//   - stroke it with the pointer: it enjoys it in one of four ways, with hearts or sparkles
//   - press and hold: a hug
//   - drag: carry it anywhere; let go and it flies home on its jetpack, trailing exhaust.
//     You can catch it again mid-flight.
//   - double-click: it follows the pointer around; double-click anywhere (or press Esc) to send it home
//   - drag its hat off: annoyed at first, angrier each time, and finally furious with fire
//     coming out of it. Then it flies over to fetch the hat.
// Started by Logo.tsx.

import * as THREE from "three";

export interface MascotParts {
  host: HTMLElement; // the header slot the mascot lives in
  actor: HTMLElement; // moves around the page; holds the canvas and the hit areas
  canvas: HTMLCanvasElement;
  bodyHit: HTMLElement;
  hatHit: HTMLElement;
  hatSprite: HTMLImageElement; // the hat while it is off the mascot's head
}

/** The canvas is a STAGE x STAGE square with the mascot in the middle and room to move. */
export const STAGE = 180;
const PX_PER_UNIT = 3; // one unit of the model (one "pixel" of the drawing) on screen
const CAMERA_DISTANCE = 66;
const LOOK_AT_Y = 3.2;
/** Where the hat's middle sits inside the stage, in CSS pixels. */
const HAT_SPOT = { x: 94, y: 68 };

const DEPTH = 5; // the body is 14 wide, 11 tall, 5 deep
const FRAME = 0.8; // how far the window frame stands out from the screen
/** The orange of the Studio1 logo. */
const BRAND_ORANGE = 0xf97316;

/** Cruising speeds in CSS pixels per second. */
const SPEED = { return: 470, fetch: 560, follow: 680 };

type Mode = "home" | "drag" | "follow" | "return" | "fetch";
type Face =
  | "normal" | "happy" | "love" | "wink" | "stars" | "blush" | "laugh" | "surprised"
  | "annoyed" | "angry" | "furious"
  | "code-tag" | "code-braces" | "code-prompt";
type Move = "hop" | "doublehop" | "wiggle" | "sway" | "spin" | "nod" | "squish" | "shimmy" | "peek";
type Extra = "hearts" | "sparkles";

/** What a click can do. One is picked at random each time, never the same twice running. */
const CLICKS: { face: Face; move: Move; extra?: Extra }[] = [
  { face: "code-tag", move: "hop" },
  { face: "happy", move: "wiggle" },
  { face: "code-braces", move: "spin" },
  { face: "love", move: "squish", extra: "hearts" },
  { face: "code-prompt", move: "nod" },
  { face: "wink", move: "sway" },
  { face: "stars", move: "doublehop", extra: "sparkles" },
  { face: "blush", move: "peek", extra: "hearts" },
  { face: "laugh", move: "shimmy" },
  { face: "surprised", move: "hop" },
];
const MOVE_SECONDS: Record<Move, number> = {
  hop: 0.42, doublehop: 0.75, wiggle: 0.7, sway: 1, spin: 0.75, nod: 0.6, squish: 0.45, shimmy: 0.6, peek: 0.85,
};

/** The ways it enjoys being stroked. A new one is picked each time the stroking starts. */
const PETS: { face: Face; extra: Extra; every: number }[] = [
  { face: "love", extra: "hearts", every: 170 }, // purring
  { face: "blush", extra: "hearts", every: 300 }, // leaning into it
  { face: "stars", extra: "sparkles", every: 150 }, // bouncing
  { face: "laugh", extra: "sparkles", every: 220 }, // ticklish
];

const clamp = (v: number, min: number, max: number) => Math.max(min, Math.min(max, v));

// ---- model -----------------------------------------------------------------

function box(w: number, h: number, d: number, material: THREE.Material, x = 0, y = 0, z = 0) {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), material);
  mesh.position.set(x, y, z);
  return mesh;
}

/** A fine grain so surfaces catch the light unevenly, like felt or moulded plastic. */
function grainTexture(strength: number): THREE.CanvasTexture {
  const size = 64;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  const image = ctx.createImageData(size, size);
  for (let i = 0; i < image.data.length; i += 4) {
    const v = 128 + (Math.random() - 0.5) * 255 * strength;
    image.data[i] = image.data[i + 1] = image.data[i + 2] = v;
    image.data[i + 3] = 255;
  }
  ctx.putImageData(image, 0, 0);
  const texture = new THREE.CanvasTexture(canvas);
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  texture.repeat.set(3, 3);
  return texture;
}

/** The hat's cone: a tube that tapers along a curve bending over to one side. */
function hatCone(material: THREE.Material): { mesh: THREE.Mesh; tip: THREE.Vector3 } {
  const curve = new THREE.QuadraticBezierCurve3(
    new THREE.Vector3(0, 0, 0),
    new THREE.Vector3(0.6, 7.4, 0),
    new THREE.Vector3(6, 4.6, 0),
  );
  const rings = 28;
  const sides = 32;
  const positions: number[] = [];
  const indices: number[] = [];
  const zAxis = new THREE.Vector3(0, 0, 1);
  for (let i = 0; i <= rings; i++) {
    const t = i / rings;
    const point = curve.getPoint(t);
    const normal = new THREE.Vector3().crossVectors(zAxis, curve.getTangent(t)).normalize();
    const radius = 4.3 * (1 - t) ** 1.15 + 0.7;
    for (let j = 0; j <= sides; j++) {
      const a = (j / sides) * Math.PI * 2;
      positions.push(
        point.x + radius * Math.cos(a) * normal.x,
        point.y + radius * Math.cos(a) * normal.y,
        point.z + radius * Math.sin(a),
      );
    }
  }
  for (let i = 0; i < rings; i++) {
    for (let j = 0; j < sides; j++) {
      const a = i * (sides + 1) + j;
      const b = a + sides + 1;
      indices.push(a, a + 1, b, b, a + 1, b + 1);
    }
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  geometry.setIndex(indices);
  geometry.computeVertexNormals();
  return { mesh: new THREE.Mesh(geometry, material), tip: curve.getPoint(1) };
}

// ---- face: pixel art drawn onto the screen ----------------------------------

const FACE_W = 48; // 4 texture pixels per model unit; the screen is 12 x 8 units
const FACE_H = 32;

/** 5 x 7 pixel glyphs for the code expressions. */
const GLYPHS: Record<string, string[]> = {
  "<": ["00010", "00100", "01000", "10000", "01000", "00100", "00010"],
  ">": ["01000", "00100", "00010", "00001", "00010", "00100", "01000"],
  "/": ["00001", "00010", "00010", "00100", "01000", "01000", "10000"],
  "{": ["00110", "00100", "00100", "01000", "00100", "00100", "00110"],
  "}": ["01100", "00100", "00100", "00010", "00100", "00100", "01100"],
  "_": ["00000", "00000", "00000", "00000", "00000", "00000", "11111"],
  " ": ["00000", "00000", "00000", "00000", "00000", "00000", "00000"],
};
const HEART = ["0110110", "1111111", "1111111", "0111110", "0011100", "0001000"];
const SPARKLE = ["0001000", "0001000", "0011100", "1111111", "0011100", "0001000", "0001000"];

function drawBitmap(ctx: CanvasRenderingContext2D, rows: string[], x: number, y: number, cell: number) {
  rows.forEach((row, r) => {
    for (let c = 0; c < row.length; c++) {
      if (row[c] === "1") ctx.fillRect(x + c * cell, y + r * cell, cell, cell);
    }
  });
}

function drawGlyphs(ctx: CanvasRenderingContext2D, text: string) {
  const cell = 2; // texture pixels per glyph pixel
  const advance = 6 * cell;
  let x = Math.round((FACE_W - (text.length * advance - cell)) / 2);
  for (const char of text) {
    drawBitmap(ctx, GLYPHS[char] ?? GLYPHS[" "], x, (FACE_H - 7 * cell) / 2, cell);
    x += advance;
  }
}

function drawFace(ctx: CanvasRenderingContext2D, face: Face, lookX: number, lookY: number, blink: boolean) {
  ctx.clearRect(0, 0, FACE_W, FACE_H);
  const left = 13 + Math.round(lookX); // left edge of each eye
  const right = 29 + Math.round(lookX);
  const mid = 16 + Math.round(lookY);

  if (face === "code-tag" || face === "code-braces" || face === "code-prompt") {
    ctx.fillStyle = "#6ee7a8";
    drawGlyphs(ctx, face === "code-tag" ? "</>" : face === "code-braces" ? "{ }" : ">_");
    return;
  }
  if (face === "love") {
    ctx.fillStyle = "#ff5c8a";
    drawBitmap(ctx, HEART, left - 4, mid - 6, 2);
    drawBitmap(ctx, HEART, right - 4, mid - 6, 2);
    return;
  }
  if (face === "stars") {
    ctx.fillStyle = "#ffd84a";
    drawBitmap(ctx, SPARKLE, left - 4, mid - 7, 2);
    drawBitmap(ctx, SPARKLE, right - 4, mid - 7, 2);
    return;
  }
  if (face === "laugh") {
    // eyes squeezed shut: > <
    ctx.fillStyle = "#ffffff";
    drawBitmap(ctx, GLYPHS[">"], left - 2, mid - 7, 2);
    drawBitmap(ctx, GLYPHS["<"], right - 2, mid - 7, 2);
    return;
  }
  if (face === "wink") {
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(left, mid - 6, 6, 13);
    [4, 2, 0, 2, 4].forEach((dy, i) => ctx.fillRect(right - 2 + i * 2, mid - 4 + dy, 2, 4));
    return;
  }
  if (face === "blush") {
    ctx.fillStyle = "#ffffff";
    for (const x of [left - 2, right - 2]) {
      [4, 2, 0, 2, 4].forEach((dy, i) => ctx.fillRect(x + i * 2, mid - 6 + dy, 2, 4));
    }
    ctx.fillStyle = "#ff7aa2";
    ctx.fillRect(left - 6, mid + 5, 6, 3);
    ctx.fillRect(right + 6, mid + 5, 6, 3);
    return;
  }
  if (face === "happy") {
    ctx.fillStyle = "#ffffff";
    for (const x of [left - 2, right - 2]) {
      [4, 2, 0, 2, 4].forEach((dy, i) => ctx.fillRect(x + i * 2, mid - 4 + dy, 2, 4));
    }
    return;
  }
  if (face === "annoyed") {
    // half-closed eyes under flat brows: not happy, not yet angry
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(left, mid, 6, 6);
    ctx.fillRect(right, mid, 6, 6);
    ctx.fillRect(left - 1, mid - 4, 8, 2);
    ctx.fillRect(right - 1, mid - 4, 8, 2);
    return;
  }
  if (face === "angry" || face === "furious") {
    ctx.fillStyle = face === "furious" ? "#ffd166" : "#ff6b5e";
    ctx.fillRect(left, mid - 2, 6, 8);
    ctx.fillRect(right, mid - 2, 6, 8);
    // brows slanting down toward the middle
    for (let i = 0; i < 5; i++) {
      ctx.fillRect(left - 3 + i * 2, mid - 9 + i, 3, 2);
      ctx.fillRect(right + 6 - i * 2, mid - 9 + i, 3, 2);
    }
    return;
  }
  ctx.fillStyle = "#ffffff";
  if (blink) {
    ctx.fillRect(left, mid, 6, 2);
    ctx.fillRect(right, mid, 6, 2);
  } else if (face === "surprised") {
    ctx.fillRect(left - 1, mid - 8, 8, 16);
    ctx.fillRect(right - 1, mid - 8, 8, 16);
  } else {
    ctx.fillRect(left, mid - 6, 6, 13);
    ctx.fillRect(right, mid - 6, 6, 13);
  }
}

// ---- build ------------------------------------------------------------------

function buildMascot() {
  const grain = grainTexture(0.5);
  const orange = new THREE.MeshStandardMaterial({ color: BRAND_ORANGE, roughness: 0.55, bumpMap: grain, bumpScale: 0.6 });
  const orangeDeep = new THREE.MeshStandardMaterial({ color: 0x9a3412, roughness: 0.6 });
  const screen = new THREE.MeshStandardMaterial({ color: 0x0b0b0d, roughness: 0.2, metalness: 0.3 });
  const felt = new THREE.MeshStandardMaterial({ color: 0xdc2626, roughness: 0.85, bumpMap: grain, bumpScale: 1.2 });
  const fluff = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 1, bumpMap: grain, bumpScale: 2 });

  const head = new THREE.Group();
  const body = new THREE.Group();
  head.add(body);

  // Body: two overlapping slabs leave one-unit notches at the corners, like pixel art.
  body.add(box(12, 11, DEPTH, orange), box(14, 9, DEPTH, orange));

  // Frame standing proud of the screen, so the screen sits in a real recess.
  const front = DEPTH / 2;
  const frameZ = front + FRAME / 2;
  body.add(
    box(12, 2, FRAME, orange, 0, 4.5, frameZ), // title bar
    box(12, 1, FRAME, orange, 0, -5, frameZ),
    box(1, 9, FRAME, orange, -6.5, 0, frameZ),
    box(1, 9, FRAME, orange, 6.5, 0, frameZ),
    box(12, 8, 0.2, screen, 0, -0.5, front + 0.1),
  );
  for (const x of [-4.5, -2.5, -0.5]) {
    body.add(box(1, 1, 0.3, orangeDeep, x, 4.5, front + FRAME));
  }

  // Face: a pixel-art texture just in front of the screen.
  const faceCanvas = document.createElement("canvas");
  faceCanvas.width = FACE_W;
  faceCanvas.height = FACE_H;
  const faceTexture = new THREE.CanvasTexture(faceCanvas);
  faceTexture.magFilter = THREE.NearestFilter;
  faceTexture.minFilter = THREE.LinearFilter;
  faceTexture.generateMipmaps = false;
  faceTexture.colorSpace = THREE.SRGBColorSpace;
  const face = new THREE.Mesh(
    new THREE.PlaneGeometry(12, 8),
    new THREE.MeshBasicMaterial({ map: faceTexture, transparent: true, toneMapped: false }),
  );
  face.position.set(0, -0.5, front + 0.24);
  body.add(face);

  // Hat: fluffy brim, bent felt cone, pom-pom. Squashed front to back to sit on the slim body.
  const hat = new THREE.Group();
  const brim = new THREE.Mesh(new THREE.TorusGeometry(4.2, 1.35, 20, 48), fluff);
  brim.rotation.x = Math.PI / 2;
  const cone = hatCone(felt);
  const pom = new THREE.Mesh(new THREE.SphereGeometry(1.6, 24, 16), fluff);
  pom.position.copy(cone.tip).add(new THREE.Vector3(0.9, -0.4, 0));
  hat.add(brim, cone.mesh, pom);
  hat.scale.set(1, 1, 0.72);
  hat.position.set(-0.6, 6.3, 0);
  hat.rotation.z = 0.1;
  head.add(hat);

  return { head, body, hat, orange, faceCanvas, faceTexture };
}

// ---- smoke and fire: particles drawn on a canvas laid over the page ------------------

interface Puff {
  x: number; y: number; vx: number; vy: number;
  age: number; life: number; size: number; grow: number;
  rot: number; spin: number; shape: number;
}
interface Ember {
  x: number; y: number; vx: number; vy: number;
  age: number; life: number; size: number; rise: number; seed: number;
}

/** A lumpy, soft-edged cloud: several faint blobs piled up off-centre. */
function puffSprite(rgb: string): HTMLCanvasElement {
  const size = 96;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  for (let i = 0; i < 9; i++) {
    const angle = Math.random() * Math.PI * 2;
    const reach = Math.random() * 13;
    const x = size / 2 + Math.cos(angle) * reach;
    const y = size / 2 + Math.sin(angle) * reach;
    const radius = 20 + Math.random() * 12;
    const blob = ctx.createRadialGradient(x, y, 0, x, y, radius);
    blob.addColorStop(0, `rgba(${rgb}, 0.26)`);
    blob.addColorStop(0.5, `rgba(${rgb}, 0.11)`);
    blob.addColorStop(1, `rgba(${rgb}, 0)`);
    ctx.fillStyle = blob;
    ctx.fillRect(0, 0, size, size);
  }
  return canvas;
}

/** A soft round glow in one colour: the building block of a flame. */
function glowSprite(rgb: string): HTMLCanvasElement {
  const size = 64;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  const glow = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  glow.addColorStop(0, `rgba(${rgb}, 1)`);
  glow.addColorStop(0.3, `rgba(${rgb}, 0.6)`);
  glow.addColorStop(0.65, `rgba(${rgb}, 0.16)`);
  glow.addColorStop(1, `rgba(${rgb}, 0)`);
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, size, size);
  return canvas;
}

function createParticles() {
  const canvas = document.createElement("canvas");
  canvas.className = "mascot-smoke";
  document.body.appendChild(canvas);
  const ctx = canvas.getContext("2d")!;
  const shapes = [0, 1, 2, 3];
  const smokeSprites = {
    dark: shapes.map(() => puffSprite("214, 214, 220")), // pale smoke for the dark theme
    light: shapes.map(() => puffSprite("96, 96, 104")), // darker smoke for the light theme
  };
  // A flame particle cools as it ages: white-hot, yellow, orange, then deep red.
  const heat = [glowSprite("255, 250, 225"), glowSprite("255, 205, 80"), glowSprite("255, 122, 26"), glowSprite("196, 44, 14")];
  const puffs: Puff[] = [];
  const embers: Ember[] = [];
  let scale = 1;
  let dirty = false;

  function resize() {
    scale = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(window.innerWidth * scale);
    canvas.height = Math.round(window.innerHeight * scale);
  }
  resize();

  /** Adds one puff of smoke at (x, y) moving at (vx, vy) pixels per second. */
  function smoke(x: number, y: number, vx: number, vy: number, size: number, life: number) {
    if (puffs.length > 600) return;
    puffs.push({
      x, y, vx, vy, age: 0, life, size, grow: 38 + Math.random() * 30,
      rot: Math.random() * Math.PI * 2, spin: (Math.random() - 0.5) * 1.6,
      shape: Math.floor(Math.random() * shapes.length),
    });
  }

  /** Adds one bit of flame. `rise` is how hard hot air pulls it upward (0 for a jet). */
  function flame(x: number, y: number, vx: number, vy: number, size: number, life: number, rise: number) {
    if (embers.length > 1200) return;
    embers.push({ x, y, vx, vy, age: 0, life, size, rise, seed: Math.random() * 100 });
  }

  function step(dt: number, seconds: number) {
    if (puffs.length === 0 && embers.length === 0) {
      if (dirty) {
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.clearRect(0, 0, canvas.width, canvas.height);
      }
      dirty = false;
      return;
    }
    const light = document.documentElement.dataset.theme === "light";
    const grey = light ? smokeSprites.light : smokeSprites.dark;
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    ctx.clearRect(0, 0, window.innerWidth, window.innerHeight);

    ctx.globalCompositeOperation = "source-over";
    const drag = Math.exp(-2.6 * dt); // the air slows it quickly
    for (let i = puffs.length - 1; i >= 0; i--) {
      const p = puffs[i];
      p.age += dt;
      if (p.age >= p.life) {
        puffs.splice(i, 1);
        continue;
      }
      p.vx *= drag;
      p.vy = p.vy * drag - 16 * dt; // warm smoke drifts back up
      p.x += (p.vx + Math.sin(seconds * 2.3 + p.rot * 3) * 9) * dt; // slow curling, different for every puff
      p.y += p.vy * dt;
      p.rot += p.spin * dt;
      const t = p.age / p.life;
      const size = p.size + p.grow * p.age;
      ctx.save();
      ctx.translate(p.x, p.y);
      ctx.rotate(p.rot);
      ctx.globalAlpha = Math.min(1, t / 0.15) * (1 - t) ** 1.5 * 0.36;
      ctx.drawImage(grey[p.shape], -size / 2, -size / 2, size, size);
      ctx.restore();
    }

    // Fire adds light to what is behind it; on a white page that would vanish, so there it is painted on.
    ctx.globalCompositeOperation = light ? "source-over" : "lighter";
    for (let i = embers.length - 1; i >= 0; i--) {
      const e = embers[i];
      e.age += dt;
      if (e.age >= e.life) {
        embers.splice(i, 1);
        continue;
      }
      e.vy -= e.rise * dt;
      e.x += (e.vx + Math.sin(seconds * 13 + e.seed) * e.rise * 0.07) * dt; // flames lick from side to side
      e.y += e.vy * dt;
      const t = e.age / e.life;
      const size = e.size * (1 - 0.72 * t); // a flame narrows to a point
      const stage = Math.min(2.999, t * 3.4); // which two colours it is between
      const k = Math.floor(stage);
      const mix = stage - k;
      const alpha = (1 - t) ** 0.8 * (light ? 0.55 : 0.4);
      ctx.globalAlpha = alpha * (1 - mix);
      ctx.drawImage(heat[k], e.x - size / 2, e.y - size / 2, size, size);
      ctx.globalAlpha = alpha * mix;
      ctx.drawImage(heat[k + 1], e.x - size / 2, e.y - size / 2, size, size);
    }
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = "source-over";
    dirty = true;
  }

  return { smoke, flame, step, resize, remove: () => canvas.remove() };
}

// ---- hearts, drawn in the page -------------------------------------------------

const POP_SVG: Record<Extra, string> = {
  hearts: '<svg viewBox="0 0 7 6" shape-rendering="crispEdges"><path fill="currentColor" d="M1 0h2v1h1V0h2v1h1v2H6v1H5v1H4v1H3V5H2V4H1V3H0V1h1z"/></svg>',
  sparkles: '<svg viewBox="0 0 7 7" shape-rendering="crispEdges"><path fill="currentColor" d="M3 0h1v2h1v1h2v1H5v1H4v2H3V5H2V4H0V3h2V2h1z"/></svg>',
};
const POP_COLOURS: Record<Extra, string[]> = { hearts: ["#ff5c8a", "#ff8fb1"], sparkles: ["#ffd84a", "#fff1a8"] };

/** Pops a heart or sparkle out at (x, y); it drifts by (dx, dy) and fades. */
function pop(kind: Extra, x: number, y: number, dx: number, dy: number, size: number) {
  const el = document.createElement("span");
  el.className = "mascot-fx mascot-fx-heart";
  const colours = POP_COLOURS[kind];
  const colour = colours[Math.floor(Math.random() * colours.length)];
  el.style.cssText = `left:${x}px;top:${y}px;width:${size}px;height:${size}px;color:${colour};--dx:${dx}px;--dy:${dy}px;--spin:${(Math.random() - 0.5) * 50}deg`;
  el.innerHTML = POP_SVG[kind]; // a constant, not page data
  el.addEventListener("animationend", () => el.remove(), { once: true });
  document.body.appendChild(el);
}

// ---- behaviour --------------------------------------------------------------

/** Starts the mascot. Returns a function that stops it and frees the GPU resources. */
export function startMascot(parts: MascotParts): () => void {
  const { host, actor, canvas, bodyHit, hatHit, hatSprite } = parts;

  const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true });
  const scene = new THREE.Scene();
  const fov = THREE.MathUtils.radToDeg(2 * Math.atan(STAGE / PX_PER_UNIT / 2 / CAMERA_DISTANCE));
  const camera = new THREE.PerspectiveCamera(fov, 1, 1, 300);
  camera.position.set(0, LOOK_AT_Y + 0.8, CAMERA_DISTANCE);
  camera.lookAt(0, LOOK_AT_Y, 0);

  scene.add(new THREE.HemisphereLight(0xffffff, 0x7a3b12, 1.3));
  const key = new THREE.DirectionalLight(0xffffff, 2.4);
  key.position.set(-14, 20, 24);
  const fill = new THREE.DirectionalLight(0xffffff, 0.9);
  fill.position.set(4, 2, 30);
  const rim = new THREE.DirectionalLight(0xffc48a, 1.1);
  rim.position.set(18, 6, -10);
  scene.add(key, fill, rim);

  const { head, body, hat, orange, faceCanvas, faceTexture } = buildMascot();
  scene.add(head);
  const faceCtx = faceCanvas.getContext("2d")!;
  const calm = new THREE.Color(BRAND_ORANGE);
  const furious = new THREE.Color(0xef4444);

  /** Match the canvas to the screen's real pixels, so it stays sharp however far the page is zoomed. */
  function resize() {
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 8));
    renderer.setSize(STAGE, STAGE, false);
  }
  resize();

  // ---- state
  let mode: Mode = "home";
  let following = false; // a double-click toggles this; it survives drags and hat fetches
  const pos = { x: 0, y: 0 }; // middle of the stage in the viewport, while away from home
  const vel = { x: 0, y: 0 };
  const mouse = { x: window.innerWidth / 2, y: window.innerHeight / 2, movedAt: 0 };
  let grab = { x: 0, y: 0 }; // pointer-to-middle offset while dragging
  let press: { x: number; y: number; at: number; target: "body" | "hat"; dragging: boolean; hugged: boolean } | null = null;
  let lastClickAt = 0;
  let lastReaction = -1;
  let petStyle = 0;
  let wasPetted = false;
  let faceOverride: { face: Face; until: number } | null = null;
  let move: { kind: Move; at: number } | null = null;
  let landAt = -10;
  let yawNow = -0.5;
  let pitchNow = 0.16;
  let rollNow = 0;
  let hatOn = true;
  let hatHeld = false;
  let angryUntil = 0;
  const hatAt = { x: 0, y: 0 }; // top-left of the hat sprite in the viewport
  // How fed up it is. Each hat grab adds to it and holding the hat keeps adding; it cools off once
  // the hat is back (faster when petted). Under 0.4 it is only annoyed, then angry, and from 0.75 furious.
  let rage = 0;
  let anger = 0; // 0..1, eased: how angry it looks right now
  let fire = 0; // 0..1, eased
  let thrust = 0; // 0..1, eased
  let stroke = 0; // how far the pointer has travelled over it lately, in pixels
  let strokedAt = 0;
  let nextHeartAt = 0;
  // Particles still to emit, carried between frames so the rate stays even.
  let smokeOwed = 0;
  let jetOwed = 0;
  let furyOwed = 0;
  const lastNozzle = [{ x: 0, y: 0, set: false }, { x: 0, y: 0, set: false }];
  const fx = createParticles();
  let faceKey = "";

  const buzz = (ms: number) => navigator.vibrate?.(ms);

  function homeCentre() {
    const rect = host.getBoundingClientRect();
    const style = getComputedStyle(actor);
    // The actor's resting offset inside the host comes from the stylesheet (see .mascot-actor).
    const left = parseFloat(style.getPropertyValue("--home-x")) || 0;
    const top = parseFloat(style.getPropertyValue("--home-y")) || 0;
    return { x: rect.left + left + STAGE / 2, y: rect.top + top + STAGE / 2 };
  }
  const centreNow = () => (mode === "home" ? homeCentre() : pos);

  function leaveHome() {
    if (mode !== "home") return;
    const centre = homeCentre();
    pos.x = centre.x;
    pos.y = centre.y;
    vel.x = vel.y = 0;
    actor.classList.add("free");
  }

  function arriveHome(now: number, seen = true) {
    const c = { x: pos.x, y: pos.y };
    mode = "home";
    actor.classList.remove("free");
    actor.style.transform = "";
    vel.x = vel.y = 0;
    if (!seen) return;
    landAt = now / 1000;
    // A little dust kicked out sideways as it sits down.
    for (let i = 0; i < 12; i++) {
      const side = i % 2 === 0 ? -1 : 1;
      fx.smoke(c.x + side * (4 + Math.random() * 10), c.y + 24, side * (40 + Math.random() * 70), -6 - Math.random() * 14, 10 + Math.random() * 6, 0.5 + Math.random() * 0.35);
    }
  }

  function showFace(face: Face, ms: number, now = performance.now()) {
    faceOverride = { face, until: now + ms };
  }

  /** Pops hearts or sparkles out around its head. */
  function pops(kind: Extra, count: number) {
    const c = centreNow();
    for (let i = 0; i < count; i++) {
      const side = Math.random() - 0.5;
      pop(kind, c.x + side * 44 - 6, c.y - 30 + Math.random() * 14, side * 46, -46 - Math.random() * 34, 10 + Math.random() * 7);
    }
  }

  /** A picture of just the hat, facing forward, to carry around while it is off the head. */
  function snapshotHat(): string {
    const saved = head.rotation.clone();
    const savedPos = head.position.clone();
    const savedScale = head.scale.clone();
    head.rotation.set(0, 0, 0);
    head.position.set(0, 0, 0);
    head.scale.set(1, 1, 1);
    body.visible = false;
    renderer.render(scene, camera);
    const url = canvas.toDataURL("image/png");
    body.visible = true;
    head.rotation.copy(saved);
    head.position.copy(savedPos);
    head.scale.copy(savedScale);
    return url;
  }

  function wearHat(now: number) {
    hatOn = true;
    hatHeld = false;
    hat.visible = true;
    hatSprite.style.display = "none";
    hatHit.style.pointerEvents = "";
    angryUntil = 0;
    showFace("happy", 1100, now);
    move = { kind: "hop", at: now / 1000 };
    buzz(15);
  }

  function toggleFollow(now: number) {
    following = !following;
    if (following) {
      leaveHome();
      if (mode === "home" || mode === "return") mode = "follow";
      showFace("happy", 900, now);
    } else if (mode === "follow") {
      mode = "return";
    }
    buzz(20);
  }

  // ---- pointer
  function onMouse(event: PointerEvent) {
    mouse.x = event.clientX;
    mouse.y = event.clientY;
    mouse.movedAt = performance.now();
  }

  function onDown(target: "body" | "hat") {
    return (event: PointerEvent) => {
      if (event.button !== 0) return;
      event.preventDefault(); // no text selection or image drag while playing
      (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
      press = { x: event.clientX, y: event.clientY, at: performance.now(), target, dragging: false, hugged: false };
      onMouse(event);
    };
  }

  function onMove(event: PointerEvent) {
    onMouse(event);
    if (!press) {
      // No button held: moving over the body is stroking it.
      if (event.currentTarget === bodyHit) {
        stroke += Math.hypot(event.movementX, event.movementY);
        strokedAt = performance.now();
      }
      return;
    }
    if (!press.dragging && Math.hypot(event.clientX - press.x, event.clientY - press.y) > 5) {
      press.dragging = true;
      buzz(10);
      if (press.target === "body") {
        leaveHome();
        grab = { x: pos.x - event.clientX, y: pos.y - event.clientY };
        mode = "drag";
      } else if (hatOn) {
        // Take the hat: swap the 3D hat for a picture of it that follows the pointer.
        const rect = actor.getBoundingClientRect();
        hatSprite.src = snapshotHat();
        grab = { x: rect.left - event.clientX, y: rect.top - event.clientY };
        hatOn = false;
        hatHeld = true;
        rage = Math.min(1, rage + 0.3);
        hat.visible = false;
        hatHit.style.pointerEvents = "none";
        hatSprite.style.display = "block";
      }
    }
    if (press.dragging && press.target === "hat" && hatHeld) {
      hatAt.x = event.clientX + grab.x;
      hatAt.y = event.clientY + grab.y;
      hatSprite.style.transform = `translate(${hatAt.x}px, ${hatAt.y}px) rotate(${clamp(event.movementX, -14, 14)}deg)`;
    }
  }

  function onUp() {
    const released = press;
    press = null;
    if (!released) return;
    const now = performance.now();
    if (!released.dragging) {
      if (released.target === "hat" && !hatOn) return;
      // Two clicks close together are a double-click. (The browser's own dblclick does not fire
      // here, because the press is cancelled to keep the page from selecting text.)
      if (released.target === "body" && now - lastClickAt < 380) {
        lastClickAt = 0;
        toggleFollow(now);
        return;
      }
      if (released.hugged) return; // that press was a hug, not a click
      lastClickAt = now;
      let pick = Math.floor(Math.random() * CLICKS.length);
      if (pick === lastReaction) pick = (pick + 1) % CLICKS.length;
      lastReaction = pick;
      const reaction = CLICKS[pick];
      showFace(reaction.face, 1300, now);
      move = { kind: reaction.move, at: now / 1000 };
      if (reaction.extra) pops(reaction.extra, 3);
      buzz(12);
      return;
    }
    if (released.target === "body") {
      mode = following ? "follow" : "return";
      // It keeps a little of the throw and drops for a moment before the jetpack catches it.
      vel.x = clamp(vel.x * 0.35, -420, 420);
      vel.y = clamp(vel.y * 0.35, -420, 420) + 130;
      return;
    }
    if (hatHeld) {
      hatHeld = false;
      hatSprite.style.transform = `translate(${hatAt.x}px, ${hatAt.y}px)`;
      const rect = actor.getBoundingClientRect();
      if (Math.hypot(hatAt.x - rect.left, hatAt.y - rect.top) < 26) {
        wearHat(now); // dropped back on its head
      } else {
        angryUntil = now + 700 + rage * 900; // fume for a moment, longer the angrier it is, then go and get it
      }
    }
  }

  /** Two quick clicks anywhere else on the page send it home. */
  let lastPageClickAt = 0;
  function onPageClick(event: MouseEvent) {
    if (event.target === bodyHit || event.target === hatHit) return; // handled in onUp
    const now = performance.now();
    if (following && now - lastPageClickAt < 400) {
      lastPageClickAt = 0;
      toggleFollow(now);
    } else {
      lastPageClickAt = now;
    }
  }

  function onKey(event: KeyboardEvent) {
    if (event.key === "Escape" && following) toggleFollow(performance.now());
  }

  // ---- frame
  function step(now: number, dt: number) {
    const seconds = now / 1000;
    const hatGone = !hatOn;

    // Start the hat fetch once the fuming is over.
    if (hatGone && !hatHeld && now > angryUntil && mode !== "fetch" && mode !== "drag") {
      leaveHome();
      mode = "fetch";
    }

    // ---- where it is
    let target: { x: number; y: number } | null = null;
    let topSpeed = 0;
    let longHaul = false;
    if (mode === "drag") {
      const nx = mouse.x + grab.x;
      const ny = mouse.y + grab.y;
      if (dt > 0) {
        vel.x += ((nx - pos.x) / dt - vel.x) * 0.3;
        vel.y += ((ny - pos.y) / dt - vel.y) * 0.3;
      }
      pos.x = nx;
      pos.y = ny;
    } else if (mode === "follow") {
      // Trail the pointer at a polite distance instead of sitting on it.
      const tx = mouse.x + 58;
      const ty = mouse.y + 52;
      target = Math.hypot(tx - pos.x, ty - pos.y) > 26 ? { x: tx, y: ty } : { x: pos.x, y: pos.y };
      topSpeed = SPEED.follow;
    } else if (mode === "return") {
      target = homeCentre();
      topSpeed = SPEED.return;
      longHaul = true;
      // Scrolling can leave it off screen. If its seat is off screen too, nobody is watching: just sit
      // down. If the seat is in view, start from the screen edge so it is seen flying in.
      const edge = STAGE / 2;
      const gone = pos.y < -edge || pos.y > window.innerHeight + edge || pos.x < -edge || pos.x > window.innerWidth + edge;
      if (gone) {
        if (target.y < -30 || target.y > window.innerHeight + 30) {
          arriveHome(now, false);
          target = null;
        } else {
          pos.x = clamp(pos.x, -edge, window.innerWidth + edge);
          pos.y = clamp(pos.y, -edge, window.innerHeight + edge);
        }
      }
    } else if (mode === "fetch") {
      target = { x: hatAt.x + STAGE / 2, y: hatAt.y + STAGE / 2 };
      topSpeed = SPEED.fetch + rage * 160; // the angrier, the more of a hurry
      longHaul = true;
    }

    if (target) {
      // Steer toward the target: build speed slowly, cruise, then ease off as it gets close.
      const dx = target.x - pos.x;
      const dy = target.y - pos.y;
      const far = Math.hypot(dx, dy);
      // Only a trip longer than the screen is tall (the page was scrolled) is hurried along.
      if (longHaul && far > window.innerHeight) topSpeed = Math.max(topSpeed, far * 0.9);
      const cruise = Math.min(topSpeed, far * 4 + 28);
      const sway = mode === "follow" ? 0 : Math.sin(seconds * 2.6) * Math.min(7, far * 0.05); // a jetpack never flies dead straight
      const wantX = far > 0.01 ? (dx / far) * cruise + (-dy / far) * sway : 0;
      const wantY = far > 0.01 ? (dy / far) * cruise + (dx / far) * sway : 0;
      // Thrust has to turn its momentum around first, so it swings out of a throw before heading home.
      const grip = Math.min(1, dt * (mode === "follow" ? 6 : 3));
      vel.x += (wantX - vel.x) * grip;
      vel.y += (wantY - vel.y) * grip;
      pos.x += vel.x * dt;
      pos.y += vel.y * dt;
      if (far < 2 && mode !== "follow") {
        if (mode === "return") arriveHome(now);
        else {
          wearHat(now);
          mode = following ? "follow" : "return";
        }
      }
    }
    if (mode !== "home") {
      actor.style.transform = `translate(${pos.x - STAGE / 2}px, ${pos.y - STAGE / 2}px)`;
    }

    // ---- jetpack
    const speed = mode === "home" ? 0 : Math.hypot(vel.x, vel.y);
    const powered = mode === "return" || mode === "fetch";
    // While it follows you it is airborne the whole time, so the jets never go out: they idle when it hovers.
    const wantThrust = powered ? clamp(speed / 420, 0.35, 1) : mode === "follow" ? clamp(0.3 + speed / 420, 0.3, 1) : 0;
    thrust += (wantThrust - thrust) * Math.min(1, dt * 10);
    // Each jet is a stream of flame particles blown out of the nozzle, with smoke left behind where it ends.
    const burning = thrust > 0.06 && mode !== "home";
    const smoking = (powered && thrust > 0.12) || (mode === "follow" && thrust > 0.5); // hovering burns clean
    if (burning) jetOwed += dt * 560;
    if (smoking) smokeOwed += dt * (110 + thrust * 90);
    const down = { x: Math.sin(rollNow), y: Math.cos(rollNow) }; // which way the jets point on screen
    const flicker = 0.85 + 0.15 * Math.sin(seconds * 41) + 0.08 * Math.sin(seconds * 97);
    const blast = (130 + thrust * 190) * flicker; // how fast the flame leaves the nozzle
    const jets = burning ? Math.floor(jetOwed / 2) : 0;
    const puffsNow = smoking ? Math.floor(smokeOwed / 2) : 0;
    [-1, 1].forEach((side, i) => {
      const across = side * 10.8 * Math.cos(yawNow);
      const nozzle = {
        x: pos.x + across * down.y + 14 * down.x,
        y: pos.y + 9.6 - across * down.x + 14 * down.y,
      };
      const from = lastNozzle[i].set ? lastNozzle[i] : nozzle;
      for (let n = 0; n < jets; n++) {
        const k = Math.random(); // spread along the path since the last frame, so a fast flight leaves no gaps
        const speedOut = blast * (0.75 + Math.random() * 0.5);
        const spread = (Math.random() - 0.5) * 16;
        const head = Math.random() * dt; // already part-way out, so the stream is even instead of pulsing each frame
        fx.flame(
          from.x + (nozzle.x - from.x) * k + (Math.random() - 0.5) * 3 + down.x * speedOut * head,
          from.y + (nozzle.y - from.y) * k + (Math.random() - 0.5) * 3 + down.y * speedOut * head,
          down.x * speedOut + down.y * spread + vel.x,
          down.y * speedOut - down.x * spread + vel.y,
          (15 + Math.random() * 6) * (0.75 + thrust * 0.35),
          0.13 + Math.random() * 0.11,
          0,
        );
      }
      const reach = blast * 0.16; // about where the flame gives out
      for (let n = 0; n < puffsNow; n++) {
        const out = 70 + Math.random() * 60;
        fx.smoke(
          nozzle.x + down.x * reach + (Math.random() - 0.5) * 5,
          nozzle.y + down.y * reach + (Math.random() - 0.5) * 5,
          down.x * out + vel.x * 0.3 + (Math.random() - 0.5) * 30,
          down.y * out + vel.y * 0.3 + (Math.random() - 0.5) * 30,
          12 + Math.random() * 7,
          0.8 + Math.random() * 0.8,
        );
      }
      lastNozzle[i].x = nozzle.x;
      lastNozzle[i].y = nozzle.y;
      lastNozzle[i].set = burning;
    });
    if (burning) jetOwed %= 2;
    if (smoking) smokeOwed %= 2;

    // ---- petting and hugging
    if (now - strokedAt > 380) stroke = Math.max(0, stroke - dt * 500);
    const petted = stroke > 80 && !press && hatOn;
    if (petted && !wasPetted) petStyle = (petStyle + 1 + Math.floor(Math.random() * (PETS.length - 1))) % PETS.length;
    wasPetted = petted;
    const pet = PETS[petStyle];
    if (petted) {
      stroke = Math.min(stroke, 260);
      if (now > nextHeartAt) {
        nextHeartAt = now + pet.every;
        pops(pet.extra, 1);
      }
    }
    // Holding the button down on it without moving is a hug.
    if (press && press.target === "body" && !press.dragging && !press.hugged && hatOn && now - press.at > 480) {
      press.hugged = true;
      pops("hearts", 6);
      buzz(25);
    }
    const hugged = !!press?.hugged && !press.dragging;
    if (hugged && now > nextHeartAt) {
      nextHeartAt = now + 420;
      pops("hearts", 1);
    }

    // ---- mood
    rage = clamp(rage + (hatHeld ? 0.11 : hatGone ? 0 : petted ? -0.5 : -0.06) * dt, 0, 1);
    const level = !hatGone ? 0 : rage < 0.4 ? 1 : rage < 0.75 ? 2 : 3; // annoyed, angry, furious
    // Annoyed: a faint flush. Angry: redder and shaking. Furious: shaking hard, with fire.
    anger += ([0, 0.15, 0.6, 1][level] - anger) * Math.min(1, dt * 6);
    orange.color.lerpColors(calm, furious, anger * 0.85);
    fire += ((level === 3 ? 1 : 0) - fire) * Math.min(1, dt * 5);
    if (fire > 0.05) {
      // Flames pour off the top of its head and lick out of its sides, pulled upward by their own heat.
      const c = centreNow();
      furyOwed += dt * 420 * fire;
      for (; furyOwed >= 1; furyOwed--) {
        const onTop = Math.random() < 0.72;
        const side = Math.random() < 0.5 ? -1 : 1;
        const x = onTop ? (Math.random() - 0.5) * 38 : side * (19 + Math.random() * 3);
        const y = onTop ? -8 - Math.random() * 4 : -4 + Math.random() * 22;
        fx.flame(
          c.x + x,
          c.y + y,
          (onTop ? x * 0.4 : side * 30) + (Math.random() - 0.5) * 22 + vel.x * 0.6,
          -30 - Math.random() * 40 + vel.y * 0.6,
          (onTop ? 20 : 13) + Math.random() * 9,
          0.32 + Math.random() * 0.3,
          190 + Math.random() * 120,
        );
        if (Math.random() < 0.05) fx.smoke(c.x + x * 0.6, c.y - 34, (Math.random() - 0.5) * 20, -50 - Math.random() * 30, 14, 1 + Math.random() * 0.6);
      }
    }
    fx.step(dt, seconds);

    // ---- where it looks: the hat while it is gone, the pointer if it moved lately, else it idles
    const centre = centreNow();
    let yaw: number;
    let pitch: number;
    if (hatGone) {
      yaw = clamp((hatAt.x + HAT_SPOT.x - centre.x) / 260, -0.8, 0.8);
      pitch = clamp(0.1 + (hatAt.y + HAT_SPOT.y - centre.y) / 420, -0.3, 0.5);
    } else if (powered) {
      yaw = clamp(vel.x / 320, -0.7, 0.7); // face the way it is flying
      pitch = 0.1 + clamp(vel.y / 600, -0.25, 0.3);
    } else if (now - mouse.movedAt < 2600 || mode === "drag" || mode === "follow") {
      yaw = clamp((mouse.x - centre.x) / (window.innerWidth * 0.4), -1, 1) * 0.75;
      pitch = 0.1 + clamp((mouse.y - centre.y) / (window.innerHeight * 0.6), -1, 1) * 0.4;
    } else {
      yaw = 0.5 * Math.sin(seconds * 0.7) + 0.16 * Math.sin(seconds * 1.9);
      pitch = 0.14 + 0.1 * Math.sin(seconds * 0.9 + 1);
    }
    const ease = Math.min(1, dt * 6);
    yawNow += (yaw - yawNow) * ease;
    pitchNow += (pitch - pitchNow) * ease;
    // Lean into the direction of travel; swing a little while carried.
    const lean = mode === "home" ? 0 : clamp(-vel.x / (mode === "drag" ? 900 : 420), -0.5, 0.5);
    rollNow += (lean - rollNow) * Math.min(1, dt * 7);

    // ---- moves on top of that: the click reactions, purring, landing, shaking
    // A gentle bob; deeper while it hovers on its jets.
    let lift = Math.sin(seconds * 1.8) * 0.25 + (mode === "follow" ? Math.sin(seconds * 3.1) * 0.5 : 0);
    let turn = 0;
    let tip = 0;
    let tilt = 0;
    let squash = 0;
    let slide = 0;
    if (move) {
      const t = (seconds - move.at) / MOVE_SECONDS[move.kind];
      const arc = Math.sin(t * Math.PI);
      if (t >= 1) move = null;
      else if (move.kind === "hop") {
        lift += arc * 3.2;
        squash -= arc * 0.06;
      } else if (move.kind === "doublehop") lift += Math.abs(Math.sin(t * Math.PI * 2)) * 2.6;
      else if (move.kind === "wiggle") tilt += Math.sin(t * Math.PI * 4) * 0.3 * (1 - t);
      else if (move.kind === "sway") tilt += Math.sin(t * Math.PI * 2) * 0.22;
      else if (move.kind === "spin") turn += (t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2) * Math.PI * 2;
      else if (move.kind === "nod") tip += Math.sin(t * Math.PI * 4) * 0.28 * (1 - t);
      else if (move.kind === "shimmy") slide += Math.sin(t * Math.PI * 8) * 1.5 * (1 - t);
      else if (move.kind === "peek") {
        // duck down shyly, then pop back up
        lift -= arc * 2.4;
        tip += arc * 0.3;
      } else squash += arc * 0.22;
    }
    if (petted) {
      if (petStyle === 0) {
        tilt += Math.sin(seconds * 9) * 0.07; // purring
        squash += 0.07 + Math.sin(seconds * 9) * 0.02;
      } else if (petStyle === 1) {
        tilt += 0.16 + Math.sin(seconds * 3) * 0.05; // leaning into the hand
        squash += 0.04;
      } else if (petStyle === 2) {
        lift += Math.abs(Math.sin(seconds * 7)) * 1.5; // bouncing
      } else {
        slide += Math.sin(seconds * 24) * 0.45; // ticklish
        tilt += Math.sin(seconds * 12) * 0.05;
      }
    }
    if (hugged) squash += 0.16 + Math.sin(seconds * 5) * 0.02; // squeezed
    squash += Math.sin(clamp((seconds - landAt) / 0.32, 0, 1) * Math.PI) * 0.16;
    const shake = level >= 2 ? anger : 0;
    head.rotation.set(pitchNow + tip, yawNow + turn, rollNow + tilt);
    head.position.set(slide + (shake > 0.05 ? Math.sin(seconds * 62) * 0.5 * shake : 0), lift, 0);
    head.scale.set(1 + squash, 1 - squash, 1);
    if (hatOn) hat.rotation.z = 0.1 + Math.sin(seconds * 2.2) * 0.03;

    // ---- face
    if (faceOverride && now > faceOverride.until) faceOverride = null;
    let face: Face = "normal";
    if (level === 3) face = "furious";
    else if (level === 2) face = "angry";
    else if (level === 1) face = "annoyed";
    else if (mode === "drag") face = "surprised";
    else if (hugged) face = "blush";
    else if (petted) face = pet.face;
    else if (faceOverride) face = faceOverride.face;
    const blink = seconds % 4.2 < 0.13;
    const lookX = yawNow * 4;
    const lookY = (pitchNow - 0.14) * 5;
    const nextKey = `${face}|${Math.round(lookX)}|${Math.round(lookY)}|${blink}`;
    if (nextKey !== faceKey) {
      faceKey = nextKey;
      drawFace(faceCtx, face, lookX, lookY, blink);
      faceTexture.needsUpdate = true;
    }

    renderer.render(scene, camera);
  }

  let frame = 0;
  let last = performance.now();
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const downBody = onDown("body");
  const downHat = onDown("hat");
  const hits = [bodyHit, hatHit];

  // The resting pose. The still picture shown before this starts (public/mascot.png) is this frame.
  head.rotation.set(pitchNow, yawNow, 0);
  drawFace(faceCtx, "normal", yawNow * 4, 0, false);
  faceTexture.needsUpdate = true;
  renderer.render(scene, camera);

  if (!still) {
    const tick = (now: number) => {
      const dt = Math.min((now - last) / 1000, 0.05);
      last = now;
      step(now, dt);
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    window.addEventListener("pointermove", onMouse, { passive: true });
    window.addEventListener("keydown", onKey);
    window.addEventListener("click", onPageClick);
    bodyHit.addEventListener("pointerdown", downBody);
    hatHit.addEventListener("pointerdown", downHat);
    for (const hit of hits) {
      hit.addEventListener("pointermove", onMove);
      hit.addEventListener("pointerup", onUp);
      hit.addEventListener("pointercancel", onUp);
    }
  }
  const onResize = () => {
    resize();
    fx.resize();
    if (still) renderer.render(scene, camera);
  };
  window.addEventListener("resize", onResize);

  return () => {
    cancelAnimationFrame(frame);
    window.removeEventListener("pointermove", onMouse);
    window.removeEventListener("keydown", onKey);
    window.removeEventListener("click", onPageClick);
    window.removeEventListener("resize", onResize);
    bodyHit.removeEventListener("pointerdown", downBody);
    hatHit.removeEventListener("pointerdown", downHat);
    for (const hit of hits) {
      hit.removeEventListener("pointermove", onMove);
      hit.removeEventListener("pointerup", onUp);
      hit.removeEventListener("pointercancel", onUp);
    }
    actor.classList.remove("free");
    actor.style.transform = "";
    hatSprite.style.display = "none";
    hatHit.style.pointerEvents = "";
    document.querySelectorAll(".mascot-fx").forEach((el) => el.remove());
    fx.remove();
    scene.traverse((object) => {
      if (!(object instanceof THREE.Mesh)) return;
      object.geometry.dispose();
      const material = object.material as THREE.MeshStandardMaterial;
      material.bumpMap?.dispose();
      material.map?.dispose();
      material.dispose();
    });
    renderer.dispose();
  };
}
