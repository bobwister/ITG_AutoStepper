// The robot of the picture in picture in 3D, dancing the chart: an experiment, shown on request instead
// of the drawing. dancer.js says where its feet and hips are; here its bones follow, and it is drawn over
// the painted pad, seen by the camera that painted it. Or, for the live robot (robot_live's reglages.py, VUE), seen
// from the front over the same painted pad, the camera turned around it (see paintedCols); or from above, over a pad
// in 3D (pad3d.js).

import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { PANEL, STYLE, ankleOf, planDance, poseAt } from "./dancer.js";
import { PAD_WIDTH, Pad3D } from "./pad3d.js";

// The models it can dance with: the lite exports of _assets/robot_itg and _assets/robot_itg_v3. One rig for
// both (bone names, hierarchy, bind pose at rest): the lengths and places of the bones, and their rest
// orientations, are read from each. What the bones don't tell is the sole, the rubber under the foot: how far
// its middle, front to back, is ahead of the ankle at rest (`soleAhead`), and how long and wide it is (`sole`).
// v3: SoleHeel and SoleToe of _assets/robot_itg_v3/sources/build_v3.py, from 0.108 to -0.236, 0.087 either side.
export const MODELS = {
  v1: { url: "/static/pip/robot.glb", soleAhead: 0.071, sole: { length: 0.254, width: 0.108 } },
  v3: { url: "/static/pip/robot_v3.glb", soleAhead: 0.076, sole: { length: 0.344, width: 0.174 } },
};
// tools/pip_camera.py: 4.8 px off the keys on average, 8.2 at most. In panel pitches and pad-image pixels.
const PAD_CAMERA = { height: 5.4376, distance: 8.4740, pitch: 0.4499, focal: 1124.07, centre: [214.60, -35.26] };
const PAD_IMAGE_WIDTH = 425;
// Where the robot is seen from: from behind, by the camera that painted the pad; from the front, by the same camera
// turned around the pad, over the same painting (see paintedCols); from above, straight down, the screen's side (Up)
// at the top of the picture, over a pad in 3D.
export const VIEWPOINTS = ["back", "front", "top"];
// From above: the camera this high over the pad (metres), the pad this much of the picture's width.
const TOP_CAMERA = { height: 5, fill: 0.92 };
// Knees a little bent at rest, and legs never quite straight.
const KNEE_BEND = 0.045;
const STRETCH = 0.965;
// The body leans forward, as players do, and over the foot that carries it (radians).
const LEAN = { hips: 0.05, spine: 0.07, chest: 0.1 };
const SWAY = { hips: 0.06, spine: -0.035, chest: -0.05 };
// Share of the body's turn taken by each part, from the hips up: the head keeps looking at the screen.
const TWIST = { spine: 0.8, chest: 0.6, neck: 0.3, head: 0.1 };
// The arms swing against the legs, `gain` radians for each metre a foot is ahead of the other, at most `most`, eased
// into over the last `ease`: no stop against a wall.
const SWING = { gain: 1.2, most: 0.35, ease: 0.1 };

const X = new THREE.Vector3(1, 0, 0);
const Y = new THREE.Vector3(0, 1, 0);
const Z = new THREE.Vector3(0, 0, 1);
const AHEAD = new THREE.Vector3(0, 0, -1);

// Rotations about the axes of the scene, in this order: turn about y, then lean about x, then sway about z.
function turned(yaw, lean = 0, sway = 0) {
  return new THREE.Quaternion().setFromAxisAngle(Y, yaw)
    .multiply(new THREE.Quaternion().setFromAxisAngle(X, lean))
    .multiply(new THREE.Quaternion().setFromAxisAngle(Z, sway));
}

function setWorldQuaternion(bone, quaternion) {
  const parent = bone.parent.getWorldQuaternion(new THREE.Quaternion());
  bone.quaternion.copy(parent.invert().multiply(quaternion));
}

function setWorldPosition(bone, position) {
  bone.parent.updateWorldMatrix(true, false);
  bone.position.copy(bone.parent.worldToLocal(position.clone()));
}

// `value`, at most `most` either way, eased into over the last `ease` of it.
function easedClamp(value, most, ease) {
  const size = Math.abs(value);
  if (size <= most - ease) return value;
  return Math.sign(value) * (most - ease * Math.exp((most - ease - size) / ease));
}

// A frame from a direction and a second one across it.
function frame(direction, across) {
  const a = direction.clone().normalize();
  const b = across.clone().addScaledVector(a, -across.dot(a));
  if (b.lengthSq() < 1e-8) b.copy(Math.abs(a.y) < 0.9 ? Y : Z).addScaledVector(a, -(Math.abs(a.y) < 0.9 ? a.y : a.z));
  b.normalize();
  return new THREE.Matrix4().makeBasis(a, b, new THREE.Vector3().crossVectors(a, b));
}

// Frees what an object of the scene holds on the GPU.
function free(root) {
  root.traverse((object) => {
    if (object.geometry) object.geometry.dispose();
    const materials = Array.isArray(object.material) ? object.material : object.material ? [object.material] : [];
    for (const material of materials) material.dispose();
  });
}

export class Robot3D {
  /** Draws in `stage` over `pad`, the element holding the painted pad: nothing until `use` has a model ready. */
  constructor(stage, pad) {
    this.stage = stage;
    this.pad = pad;
    this.canvas = document.createElement("canvas");
    this.canvas.className = "pip-3d-view";
    this.canvas.setAttribute("aria-hidden", "true");
    pad.after(this.canvas);
    this.renderer = new THREE.WebGLRenderer({ canvas: this.canvas, alpha: true, antialias: true, powerPreference: "low-power" });
    this.renderer.setClearColor(0x000000, 0);
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera();
    this._light();
    // The pad in 3D, made when first seen from above.
    this.pad3d = null;
    this.viewpoint = null;
    this.setViewpoint("back");
    // Something else than the pose to draw again (the keys of the pad in 3D lit), the second being the same.
    this.dirty = false;
    this.steps = null;
    this.style = STYLE;
    this.plan = planDance(null);
    // The legs the plan was made for: the soles of another model stand elsewhere on their keys.
    this.planned = null;
    this.second = null;
    this.pose = null;
    this.size = null;
    this.resizer = new ResizeObserver(() => { this.size = null; });
    this.resizer.observe(this.canvas);
    // Each model, loaded once, kept to come back to it at once: name -> promise of its rig.
    this.rigs = new Map();
    this.loaded = [];
    this.rig = null;
    this.wanted = null;
    this.disposed = false;
  }

  /** The legs and places of the model dancing, for dancer.js. */
  get body() { return this.rig?.body; }

  /** The name of the model dancing (a key of MODELS), null before the first is ready. */
  get modelName() { return this.rig?.name ?? null; }

  /**
   * Dances with this model (a key of MODELS) as soon as it is ready: the one dancing goes on meanwhile, and
   * the next picture is the same moment of the dance in the new one. False if another was asked for since,
   * or the robot went away.
   */
  async use(name) {
    this.wanted = name;
    if (!this.rigs.has(name)) {
      const loading = this._load(name);
      this.rigs.set(name, loading);
      // A failed load may be tried again.
      loading.catch(() => { if (this.rigs.get(name) === loading) this.rigs.delete(name); });
    }
    const rig = await this.rigs.get(name);
    if (this.disposed || this.wanted !== name) return false;
    if (rig !== this.rig) {
      if (this.rig) this.scene.remove(this.rig.group);
      this.scene.add(rig.group);
      this.rig = rig;
      // The pose depends on the second and on the legs: drawn again on the next show.
      this.second = null;
    }
    return true;
  }

  /** Whether the robot is drawn over the painted pad (from behind or the front), not over the pad in 3D (above). */
  get painted() { return this.viewpoint !== "top"; }

  /**
   * The key of the chart (left, down, up, right) each key of the painted pad is, in the page's order: left, nearest,
   * furthest, right of the picture. From the front, the camera turned around the pad, they are the other way round:
   * on the left of the picture the robot's Right, where it steps for a Right arrow, nearest its Up. The painting reads
   * right from there too: its arrows are those keys' seen from the front (Right's pointing to the picture's left).
   */
  get paintedCols() { return this.viewpoint === "front" ? [3, 2, 1, 0] : [0, 1, 2, 3]; }

  /** Sees the robot from behind (`back`), the front (`front`), both over the painted pad, or above (`top`, over the
   *  pad in 3D): one of VIEWPOINTS. */
  setViewpoint(viewpoint) {
    if (!VIEWPOINTS.includes(viewpoint)) viewpoint = "back";
    if (viewpoint === this.viewpoint) return;
    this.viewpoint = viewpoint;
    const height = PAD_CAMERA.height * PANEL;
    const distance = PAD_CAMERA.distance * PANEL;
    if (viewpoint === "back") {
      this.camera.position.set(0, height, distance);
      this.camera.rotation.set(-PAD_CAMERA.pitch, 0, 0, "XYZ");
    } else if (viewpoint === "front") {
      // Around the pad: the robot faces the camera, its Left key on the right of the picture.
      this.camera.position.set(0, height, -distance);
      this.camera.rotation.set(-PAD_CAMERA.pitch, Math.PI, 0, "YXZ");
    } else {
      this.camera.position.set(0, TOP_CAMERA.height, 0);
      this.camera.rotation.set(-Math.PI / 2, 0, 0, "XYZ");
    }
    this.camera.updateMatrixWorld();
    const { painted } = this;
    if (!painted && !this.pad3d) {
      this.pad3d = new Pad3D();
      this.scene.add(this.pad3d.group);
    }
    if (this.pad3d) this.pad3d.group.visible = !painted;
    // On the painted pad, only the robot's shadow is drawn; the pad in 3D takes it itself.
    this.floor.visible = painted;
    // The camera's image is set again, and the robot drawn, on the next show.
    this.size = null;
  }

  /** How lit each key is, from 0 to 1 (left, down, up, right): the pad in 3D's. The painted one's are the page's. */
  light(levels) {
    if (this.pad3d?.group.visible && this.pad3d.light(levels)) this.dirty = true;
  }

  _light() {
    const environment = new THREE.PMREMGenerator(this.renderer);
    this.environment = environment.fromScene(new RoomEnvironment(), 0.04).texture;
    environment.dispose();
    this.scene.environment = this.environment;
    this.scene.environmentIntensity = 0.45;
    // The room's colours: blue above, the pad's magenta below, and its neon lights in front.
    this.scene.add(new THREE.HemisphereLight(0x9cc4ff, 0x7a2a8c, 1.1));
    const key = new THREE.DirectionalLight(0xffffff, 2.2);
    key.position.set(0.8, 5, 1.6);
    key.castShadow = true;
    key.shadow.mapSize.set(1024, 1024);
    key.shadow.bias = -0.0004;
    key.shadow.normalBias = 0.02;
    Object.assign(key.shadow.camera, { left: -1.4, right: 1.4, top: 1.4, bottom: -1.4, near: 1, far: 9 });
    this.scene.add(key);
    const cyan = new THREE.DirectionalLight(0x3fd8ff, 1.6);
    cyan.position.set(-2.5, 2.2, -3);
    this.scene.add(cyan);
    const magenta = new THREE.DirectionalLight(0xff4fd2, 1.1);
    magenta.position.set(2.5, 1, -2.5);
    this.scene.add(magenta);
    // Only the robot's shadow shows on the pad: the floor itself is the painting.
    this.floor = new THREE.Mesh(new THREE.PlaneGeometry(4, 4), new THREE.ShadowMaterial({ color: 0x02040c, opacity: 0.55 }));
    this.floor.rotation.x = -Math.PI / 2;
    this.floor.receiveShadow = true;
    this.scene.add(this.floor);
  }

  // A model and what its rig measures, out of the scene until `use` puts it there.
  async _load(name) {
    const model = MODELS[name];
    if (!model) throw new Error(`modèle « ${name} » inconnu`);
    const gltf = await new GLTFLoader().loadAsync(model.url);
    // The model faces +z: turned around, it faces the screen, its back to the camera.
    const group = new THREE.Group();
    group.rotation.y = Math.PI;
    group.add(gltf.scene);
    if (this.disposed) {
      free(group);
      throw new Error("robot 3D fermé");
    }
    gltf.scene.traverse((object) => {
      if (!object.isMesh) return;
      object.castShadow = true;
      // Its bounds are those of the robot standing still: it would vanish while stepping out of them.
      object.frustumCulled = false;
    });
    group.updateMatrixWorld(true);
    // Three.js drops the dots of node names: "thigh.L" is "thighL".
    const find = (bone) => {
      const found = gltf.scene.getObjectByName(bone.replace(".", ""));
      if (!found) throw new Error(`os « ${bone} » absent du modèle ${name}`);
      return found;
    };
    const pair = (bone) => ({ l: find(`${bone}.L`), r: find(`${bone}.R`) });
    const bones = {
      hips: find("hips"), spine: find("spine"), chest: find("chest"), neck: find("neck"), head: find("head"),
      upperArm: pair("upper_arm"), forearm: pair("forearm"), thigh: pair("thigh"), shin: pair("shin"), foot: pair("foot"),
    };
    // The bones at rest, in the scene: every pose is a rotation away from it.
    const rest = new Map();
    gltf.scene.traverse((object) => {
      if (object.isBone) rest.set(object, { q: object.getWorldQuaternion(new THREE.Quaternion()), p: object.getWorldPosition(new THREE.Vector3()) });
    });
    const at = (bone) => rest.get(bone).p;
    const hips = at(bones.hips);
    const legs = {};
    for (const foot of ["l", "r"]) {
      const [hip, knee, ankle] = [bones.thigh[foot], bones.shin[foot], bones.foot[foot]].map(at);
      const thigh = knee.distanceTo(hip);
      const shin = ankle.distanceTo(knee);
      const restFrame = (from, to) => frame(new THREE.Vector3().subVectors(to, from), AHEAD).invert();
      legs[foot] = { thigh, shin, thighFrame: restFrame(hip, knee), shinFrame: restFrame(knee, ankle) };
    }
    const body = {
      height: hips.y - KNEE_BEND,
      hip: Object.fromEntries(["l", "r"].map((foot) => [foot, at(bones.thigh[foot]).clone().sub(hips).toArray()])),
      reach: STRETCH * (legs.l.thigh + legs.l.shin),
      ankle: [0, at(bones.foot.l).y, model.soleAhead],
      sole: model.sole,
    };
    const rig = { name, group, bones, rest, legs, body };
    this.loaded.push(rig);
    return rig;
  }

  /**
   * Draws the robot at this second of the chart. `steps`: where each foot stands (playfield's padSteps);
   * `style`: how it plays them (dancer.js), the last one given if none.
   */
  show(second, steps, style = this.style) {
    if (!this.rig) return;
    if (steps !== this.steps || style.lift !== this.style.lift || style.centre !== this.style.centre || this.planned !== this.body) {
      this.steps = steps;
      this.style = { lift: style.lift, centre: style.centre };
      this.planned = this.body;
      this.plan = planDance(steps, this.style, this.body.sole);
      this.second = null;
    }
    const width = this.canvas.clientWidth;
    const height = this.canvas.clientHeight;
    if (!width || !height) return;
    if (!this.size) this._resize(width, height);
    else if (second === this.second && !this.dirty) return;
    this.dirty = false;
    if (second !== this.second) {
      this.second = second;
      this.pose = poseAt(this.plan, second, this.body);
      this._pose(this.pose);
    }
    this.renderer.render(this.scene, this.camera);
  }

  // The camera's image falls on the painted pad wherever the page has put it: from the front too, the camera turned
  // around it, each key falling where a painted one is (paintedCols). From above, the pad in 3D in the middle.
  _resize(width, height) {
    this.size = [width, height];
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.setSize(width, height, false);
    const view = this.canvas.getBoundingClientRect();
    const pad = this.pad.getBoundingClientRect();
    const scale = pad.width / PAD_IMAGE_WIDTH;
    let focal = PAD_CAMERA.focal * scale;
    let x = pad.left - view.left + PAD_CAMERA.centre[0] * scale;
    let y = pad.top - view.top + PAD_CAMERA.centre[1] * scale;
    if (this.viewpoint === "top") {
      focal = TOP_CAMERA.fill * width * TOP_CAMERA.height / PAD_WIDTH;
      [x, y] = [width / 2, height / 2];
    }
    const near = 0.1;
    this.camera.projectionMatrix.makePerspective(-x / focal * near, (width - x) / focal * near, y / focal * near, -(height - y) / focal * near, near, 40);
    this.camera.projectionMatrixInverse.copy(this.camera.projectionMatrix).invert();
    this.view = { scale, x: pad.left - view.left, y: pad.top - view.top, width, height };
  }

  _pose({ feet, hips, turn, weight, stride, air }) {
    const b = this.rig.bones;
    const restQ = (bone) => this.rig.rest.get(bone).q;
    const set = (bone, rotation) => setWorldQuaternion(bone, rotation.multiply(restQ(bone)));

    setWorldPosition(b.hips, new THREE.Vector3(hips.x, hips.y, hips.z));
    set(b.hips, turned(turn, -LEAN.hips, SWAY.hips * weight));
    set(b.spine, turned(turn * TWIST.spine, -LEAN.spine, SWAY.spine * weight));
    set(b.chest, turned(turn * TWIST.chest, -LEAN.chest, SWAY.chest * weight));
    set(b.neck, turned(turn * TWIST.neck, 0.03));
    set(b.head, turned(turn * TWIST.head, 0.08));

    // The arms swing against the legs: forward on the side of the foot behind. Out for balance on one foot or turned
    // (either way, smoothly through facing the screen). From the stride and the air the body is averaged with
    // (dancer.js's poseAt), not the feet of the moment: they follow it, not each step.
    const facing = new THREE.Vector3(-Math.sin(turn), 0, -Math.cos(turn));
    const rightAhead = stride.x * facing.x + stride.z * facing.z;
    const balance = 0.1 + 0.12 * (Math.hypot(turn, 0.05) - 0.05) + 0.08 * air;
    for (const [foot, ahead, out] of [["l", rightAhead, -1], ["r", -rightAhead, 1]]) {
      const swing = easedClamp(SWING.gain * ahead, SWING.most, SWING.ease);
      const bend = 0.4 + 0.25 * (Math.hypot(swing, 0.05) - 0.05);
      set(b.upperArm[foot], turned(turn * TWIST.chest, swing, out * balance));
      set(b.forearm[foot], turned(turn * TWIST.chest, swing + bend, out * balance));
    }

    for (const [foot, out] of [["l", -1], ["r", 1]]) this._leg(foot, feet[foot], facing, out);
  }

  // Two-bone IK: the thigh and shin bring the ankle where the foot needs it, the knee toward the toes.
  _leg(foot, pose, facing, out) {
    const { bones: b, rest, legs } = this.rig;
    const leg = legs[foot];
    const toes = new THREE.Vector3(-Math.sin(pose.yaw), 0, -Math.cos(pose.yaw));
    const pole = toes.multiplyScalar(0.6).addScaledVector(facing, 0.4)
      .add(new THREE.Vector3(facing.z, 0, -facing.x).multiplyScalar(-0.15 * out)).normalize();
    const hip = b.thigh[foot].getWorldPosition(new THREE.Vector3());
    const target = new THREE.Vector3(...ankleOf(this.body, pose));
    const toTarget = target.clone().sub(hip);
    const reach = THREE.MathUtils.clamp(toTarget.length(), Math.abs(leg.thigh - leg.shin) + 1e-3, (leg.thigh + leg.shin) * 0.9999);
    const along = toTarget.normalize();
    const ankle = hip.clone().addScaledVector(along, reach);
    const cos = (leg.thigh ** 2 + reach ** 2 - leg.shin ** 2) / (2 * leg.thigh * reach);
    const bendAxis = pole.clone().addScaledVector(along, -pole.dot(along)).normalize();
    const knee = hip.clone().addScaledVector(along, leg.thigh * cos).addScaledVector(bendAxis, leg.thigh * Math.sqrt(Math.max(0, 1 - cos * cos)));
    const aim = (bone, restFrame, direction) => {
      const rotation = new THREE.Quaternion().setFromRotationMatrix(frame(direction, pole).multiply(restFrame));
      setWorldQuaternion(bone, rotation.multiply(rest.get(bone).q));
    };
    aim(b.thigh[foot], leg.thighFrame, knee.clone().sub(hip));
    aim(b.shin[foot], leg.shinFrame, ankle.clone().sub(knee));
    setWorldQuaternion(b.foot[foot], turned(pose.yaw, -pose.pitch - (pose.tiptoe ?? 0)).multiply(rest.get(b.foot[foot]).q));
  }

  /** Where a point of the scene shows, in pixels of the pad image (425 wide): to check feet against keys. */
  padPixel(x, y, z) {
    if (!this.view) return null;
    const point = new THREE.Vector3(x, y, z).project(this.camera);
    const u = (point.x + 1) / 2 * this.view.width;
    const v = (1 - point.y) / 2 * this.view.height;
    return [(u - this.view.x) / this.view.scale, (v - this.view.y) / this.view.scale];
  }

  dispose() {
    this.disposed = true;
    this.resizer.disconnect();
    // The models out of the scene too: a model still loading frees itself (see _load).
    this.pad3d?.dispose();
    free(this.scene);
    for (const rig of this.loaded) free(rig.group);
    if (this.environment) this.environment.dispose();
    this.renderer.dispose();
    // A page gets a few WebGL contexts only: switching back and forth must not use them up.
    this.renderer.forceContextLoss();
    this.canvas.remove();
  }
}
