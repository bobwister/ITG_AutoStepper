// The pad in 3D, for the robot seen from above (robot3d.js's viewpoints): the painted pad is seen from behind (the
// front view turns the camera round it). Made as the painting is: dark glass panels on a purple metal base with a neon strip along
// its sides, and neon arrows on the four keys, cyan Left and Right, magenta Up and Down, dim until a foot is down.
//
// Robot metres, as in dancer.js: x to the right seen from behind, z toward the camera that painted the pad (Down is
// the nearest key), y up. The top of the panels is at y = 0, where the soles land.

import * as THREE from "three";
import { PANEL, PANEL_CENTRES } from "./dancer.js";

// A panel, its gap to the next showing the base; how round its corners are, how thick it is.
const TILE = 0.92 * PANEL;
const TILE_ROUND = 0.08 * PANEL;
const TILE_DEPTH = 0.03;
// The base beyond the panels, how deep it goes under them, and how far below their top it shows between them.
const MARGIN = 0.16 * PANEL;
const BASE_DEPTH = 0.12;
const BASE_TOP = -0.018;
// The pad's width, edge to edge, in metres.
export const PAD_WIDTH = 3 * PANEL + 2 * MARGIN;
// The neon strip along the base's sides: how far it stands out of them, how tall it is, its middle's height.
const STRIP = { out: 0.005, height: 0.014, at: -0.075 };
// The colours of the painted pad: its keys (left, down, up, right), its strip.
const KEY_COLOURS = ["#2fc2ff", "#ff36d4", "#ff36d4", "#2fc2ff"];
const STRIP_COLOUR = "#c44dff";
// A key's arrow as bright as the painted one's (robot.css, .pip-key): this much when no foot is on it.
const DIM = 0.35;
// The glass under an arrow, lit by it: this much of its colour once a foot is down.
const GLOW = 0.32;

/** A rectangle with rounded corners, centred, drawn counterclockwise. */
function roundedSquare(size, round) {
  const half = size / 2;
  const inner = half - round;
  const shape = new THREE.Shape();
  shape.moveTo(-inner, -half);
  shape.lineTo(inner, -half);
  shape.quadraticCurveTo(half, -half, half, -inner);
  shape.lineTo(half, inner);
  shape.quadraticCurveTo(half, half, inner, half);
  shape.lineTo(-inner, half);
  shape.quadraticCurveTo(-half, half, -half, inner);
  shape.lineTo(-half, -inner);
  shape.quadraticCurveTo(-half, -half, -inner, -half);
  return shape;
}

/** A slab of this outline, `size` wide with its bevel, `depth` deep, laid on the floor: its top at y = 0. */
function slab(size, round, depth, bevel) {
  const geometry = new THREE.ExtrudeGeometry(roundedSquare(size - 2 * bevel, Math.max(round - bevel, 0.001)), {
    depth: depth - 2 * bevel, bevelEnabled: bevel > 0, bevelThickness: bevel, bevelSize: bevel, bevelSegments: 3,
    curveSegments: 6,
  });
  // Extruded along z: turned to rise along y.
  geometry.rotateX(-Math.PI / 2);
  geometry.computeBoundingBox();
  geometry.translate(0, -geometry.boundingBox.max.y, 0);
  return geometry;
}

/** A neon arrow pointing to the top of the picture, on a clear ground: toward -z (Up) once laid on the pad. */
function arrowTexture(colour) {
  const size = 256;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const g = canvas.getContext("2d");
  const outline = new Path2D();
  const points = [[128, 40], [212, 124], [162, 124], [162, 214], [94, 214], [94, 124], [44, 124]];
  outline.moveTo(...points[0]);
  for (const point of points.slice(1)) outline.lineTo(...point);
  outline.closePath();
  g.lineJoin = "round";
  g.fillStyle = colour;
  g.globalAlpha = 0.55;
  g.fill(outline);
  g.globalAlpha = 1;
  // Its glow, wide and faint, then narrower and brighter; a white core.
  g.strokeStyle = colour;
  g.shadowColor = colour;
  for (const [blur, width] of [[36, 16], [18, 11], [6, 8]]) {
    g.shadowBlur = blur;
    g.lineWidth = width;
    g.stroke(outline);
  }
  g.shadowBlur = 0;
  g.strokeStyle = "rgba(255, 255, 255, 0.85)";
  g.lineWidth = 3.5;
  g.stroke(outline);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 8;
  return texture;
}

export class Pad3D {
  constructor() {
    this.group = new THREE.Group();
    this.textures = new Map();
    // Dark glass: little of the room's light on it, the robot's shadow still seen.
    const glass = new THREE.MeshPhysicalMaterial({ color: 0x0c0d14, metalness: 0, roughness: 0.3, specularIntensity: 0.3 });
    const metal = new THREE.MeshStandardMaterial({ color: 0x47226e, metalness: 0.7, roughness: 0.4, emissive: 0x1d0629 });
    const strip = new THREE.MeshBasicMaterial({ color: STRIP_COLOUR, toneMapped: false });

    const base = new THREE.Mesh(slab(PAD_WIDTH, 1.3 * MARGIN, BASE_DEPTH, 0.012), metal);
    base.position.y = BASE_TOP;
    base.receiveShadow = true;
    this.group.add(base);
    const neon = new THREE.Mesh(slab(PAD_WIDTH + 2 * STRIP.out, 1.3 * MARGIN + STRIP.out, STRIP.height, 0), strip);
    neon.position.y = STRIP.at + STRIP.height / 2;
    this.group.add(neon);

    const tile = slab(TILE, TILE_ROUND, TILE_DEPTH, 0.006);
    const arrow = new THREE.PlaneGeometry(TILE, TILE);
    // Laid on the floor, the top of its picture toward -z.
    arrow.rotateX(-Math.PI / 2);
    const arrows = new Map(PANEL_CENTRES.map(([x, z], col) => [`${x},${z}`, col]));
    // Each key: its arrow and its glass, lit apart.
    this.keys = [];
    for (let x = -1; x <= 1; x++) {
      for (let z = -1; z <= 1; z++) {
        const col = arrows.get(`${x},${z}`);
        const panel = new THREE.Mesh(tile, col === undefined ? glass : glass.clone());
        panel.position.set(x * PANEL, 0, z * PANEL);
        panel.receiveShadow = true;
        this.group.add(panel);
        if (col === undefined) continue;
        const colour = KEY_COLOURS[col];
        if (!this.textures.has(colour)) this.textures.set(colour, arrowTexture(colour));
        const neonArrow = new THREE.Mesh(arrow, new THREE.MeshBasicMaterial({
          map: this.textures.get(colour), transparent: true, blending: THREE.AdditiveBlending, depthWrite: false,
          toneMapped: false,
        }));
        neonArrow.position.set(x * PANEL, 0.0015, z * PANEL);
        // Pointing away from the centre: about y, -z (where it points as laid) turns toward (x, z).
        neonArrow.rotation.y = Math.atan2(-x, -z);
        neonArrow.renderOrder = 1;
        this.group.add(neonArrow);
        this.keys[col] = { arrow: neonArrow.material, glass: panel.material, colour: new THREE.Color(colour) };
      }
    }
    this.levels = [null, null, null, null];
    this.light([0, 0, 0, 0]);
  }

  /** How lit each key is, from 0 to 1, in the order of PANEL_CENTRES (left, down, up, right): true if one changed. */
  light(levels) {
    let changed = false;
    for (let col = 0; col < 4; col++) {
      const level = levels[col] ?? 0;
      if (level === this.levels[col]) continue;
      changed = true;
      this.levels[col] = level;
      const key = this.keys[col];
      // As robot.css's brightness filter on the painted keys: in the picture's own colours, not in light.
      const bright = DIM + (1 - DIM) * level;
      key.arrow.color.setRGB(bright, bright, bright, THREE.SRGBColorSpace);
      key.glass.emissive.copy(key.colour).multiplyScalar(GLOW * level);
    }
    return changed;
  }

  dispose() {
    this.group.traverse((object) => {
      if (object.geometry) object.geometry.dispose();
      if (object.material) object.material.dispose();
    });
    for (const texture of this.textures.values()) texture.dispose();
  }
}
