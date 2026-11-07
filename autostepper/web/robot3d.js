// The robot of the picture in picture in 3D, dancing the chart: an experiment, shown on request instead
// of the drawing. dancer.js says where its feet and hips are; here its bones follow, and it is drawn over
// the painted pad, seen by the camera that painted it.

import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { PANEL, ankleOf, planDance, poseAt } from "./dancer.js";

const MODEL = "/static/pip/robot.glb";
// tools/pip_camera.py: 4.8 px off the keys on average, 8.2 at most. In panel pitches and pad-image pixels.
const PAD_CAMERA = { height: 5.4376, distance: 8.4740, pitch: 0.4499, focal: 1124.07, centre: [214.60, -35.26] };
const PAD_IMAGE_WIDTH = 425;
// The middle of the sole is this far ahead of the ankle (_assets/robot_itg/sources/build.py).
const SOLE_AHEAD = 0.071;
// Knees a little bent at rest, and legs never quite straight.
const KNEE_BEND = 0.045;
const STRETCH = 0.965;
// The body leans forward, as players do, and over the foot that carries it (radians).
const LEAN = { hips: 0.05, spine: 0.07, chest: 0.1 };
const SWAY = { hips: 0.06, spine: -0.035, chest: -0.05 };
// Share of the body's turn taken by each part, from the hips up: the head keeps looking at the screen.
const TWIST = { spine: 0.8, chest: 0.6, neck: 0.3, head: 0.1 };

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

// A frame from a direction and a second one across it.
function frame(direction, across) {
  const a = direction.clone().normalize();
  const b = across.clone().addScaledVector(a, -across.dot(a));
  if (b.lengthSq() < 1e-8) b.copy(Math.abs(a.y) < 0.9 ? Y : Z).addScaledVector(a, -(Math.abs(a.y) < 0.9 ? a.y : a.z));
  b.normalize();
  return new THREE.Matrix4().makeBasis(a, b, new THREE.Vector3().crossVectors(a, b));
}

export class Robot3D {
  /** Loads the model, then draws in `stage` over `pad`, the element holding the painted pad. */
  static async create(stage, pad) {
    const robot = new Robot3D(stage, pad);
    try {
      await robot._load();
    } catch (error) {
      robot.dispose();
      throw error;
    }
    return robot;
  }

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
    this.camera.position.set(0, PAD_CAMERA.height * PANEL, PAD_CAMERA.distance * PANEL);
    this.camera.rotation.set(-PAD_CAMERA.pitch, 0, 0);
    this.camera.updateMatrixWorld();
    this._light();
    this.steps = null;
    this.plan = planDance(null);
    this.second = null;
    this.pose = null;
    this.size = null;
    this.resizer = new ResizeObserver(() => { this.size = null; });
    this.resizer.observe(this.canvas);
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

  async _load() {
    const gltf = await new GLTFLoader().loadAsync(MODEL);
    // The model faces +z: turned around, it faces the screen, its back to the camera.
    this.model = new THREE.Group();
    this.model.rotation.y = Math.PI;
    this.model.add(gltf.scene);
    this.scene.add(this.model);
    gltf.scene.traverse((object) => {
      if (!object.isMesh) return;
      object.castShadow = true;
      // Its bounds are those of the robot standing still: it would vanish while stepping out of them.
      object.frustumCulled = false;
    });
    this.scene.updateMatrixWorld(true);
    // Three.js drops the dots of node names: "thigh.L" is "thighL".
    const find = (name) => {
      const bone = gltf.scene.getObjectByName(name.replace(".", ""));
      if (!bone) throw new Error(`os « ${name} » absent du modèle`);
      return bone;
    };
    const pair = (name) => ({ l: find(`${name}.L`), r: find(`${name}.R`) });
    this.bones = {
      hips: find("hips"), spine: find("spine"), chest: find("chest"), neck: find("neck"), head: find("head"),
      upperArm: pair("upper_arm"), forearm: pair("forearm"), thigh: pair("thigh"), shin: pair("shin"), foot: pair("foot"),
    };
    // The bones at rest, in the scene: every pose is a rotation away from it.
    this.rest = new Map();
    gltf.scene.traverse((object) => {
      if (object.isBone) this.rest.set(object, { q: object.getWorldQuaternion(new THREE.Quaternion()), p: object.getWorldPosition(new THREE.Vector3()) });
    });
    const at = (bone) => this.rest.get(bone).p;
    const hips = at(this.bones.hips);
    this.legs = {};
    for (const foot of ["l", "r"]) {
      const [hip, knee, ankle] = [this.bones.thigh[foot], this.bones.shin[foot], this.bones.foot[foot]].map(at);
      const thigh = knee.distanceTo(hip);
      const shin = ankle.distanceTo(knee);
      const restFrame = (from, to) => frame(new THREE.Vector3().subVectors(to, from), AHEAD).invert();
      this.legs[foot] = { thigh, shin, thighFrame: restFrame(hip, knee), shinFrame: restFrame(knee, ankle) };
    }
    const ankleHeight = at(this.bones.foot.l).y;
    this.body = {
      height: hips.y - KNEE_BEND,
      hip: Object.fromEntries(["l", "r"].map((foot) => [foot, at(this.bones.thigh[foot]).clone().sub(hips).toArray()])),
      reach: STRETCH * (this.legs.l.thigh + this.legs.l.shin),
      ankle: [0, ankleHeight, SOLE_AHEAD],
    };
  }

  /** Draws the robot at this second of the chart. `steps`: where each foot stands (playfield's padSteps). */
  show(second, steps) {
    if (!this.model) return;
    if (steps !== this.steps) {
      this.steps = steps;
      this.plan = planDance(steps);
      this.second = null;
    }
    const width = this.canvas.clientWidth;
    const height = this.canvas.clientHeight;
    if (!width || !height) return;
    if (!this.size) this._resize(width, height);
    else if (second === this.second) return;
    this.second = second;
    this.pose = poseAt(this.plan, second, this.body);
    this._pose(this.pose);
    this.renderer.render(this.scene, this.camera);
  }

  // The camera's image falls on the painted pad wherever the page has put it.
  _resize(width, height) {
    this.size = [width, height];
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.setSize(width, height, false);
    const view = this.canvas.getBoundingClientRect();
    const pad = this.pad.getBoundingClientRect();
    const scale = pad.width / PAD_IMAGE_WIDTH;
    const focal = PAD_CAMERA.focal * scale;
    const x = pad.left - view.left + PAD_CAMERA.centre[0] * scale;
    const y = pad.top - view.top + PAD_CAMERA.centre[1] * scale;
    const near = 0.1;
    this.camera.projectionMatrix.makePerspective(-x / focal * near, (width - x) / focal * near, y / focal * near, -(height - y) / focal * near, near, 40);
    this.camera.projectionMatrixInverse.copy(this.camera.projectionMatrix).invert();
    this.view = { scale, x: pad.left - view.left, y: pad.top - view.top, width, height };
  }

  _pose({ feet, hips, turn, weight }) {
    const b = this.bones;
    const restQ = (bone) => this.rest.get(bone).q;
    const set = (bone, rotation) => setWorldQuaternion(bone, rotation.multiply(restQ(bone)));

    setWorldPosition(b.hips, new THREE.Vector3(hips.x, hips.y, hips.z));
    set(b.hips, turned(turn, -LEAN.hips, SWAY.hips * weight));
    set(b.spine, turned(turn * TWIST.spine, -LEAN.spine, SWAY.spine * weight));
    set(b.chest, turned(turn * TWIST.chest, -LEAN.chest, SWAY.chest * weight));
    set(b.neck, turned(turn * TWIST.neck, 0.03));
    set(b.head, turned(turn * TWIST.head, 0.08));

    // The arms swing against the legs: forward on the side of the foot behind. Out for balance on one foot or turned.
    const facing = new THREE.Vector3(-Math.sin(turn), 0, -Math.cos(turn));
    const ahead = (foot) => (feet[foot].x - hips.x) * facing.x + (feet[foot].z - hips.z) * facing.z;
    const balance = 0.1 + 0.12 * Math.abs(turn) + 0.08 * (1 - Math.min(feet.l.load, feet.r.load));
    for (const [foot, other, out] of [["l", "r", -1], ["r", "l", 1]]) {
      const swing = THREE.MathUtils.clamp(1.2 * (ahead(other) - ahead(foot)), -0.35, 0.35);
      const bend = 0.4 + 0.25 * Math.abs(swing);
      set(b.upperArm[foot], turned(turn * TWIST.chest, swing, out * balance));
      set(b.forearm[foot], turned(turn * TWIST.chest, swing + bend, out * balance));
    }

    for (const [foot, out] of [["l", -1], ["r", 1]]) this._leg(foot, feet[foot], facing, out);
  }

  // Two-bone IK: the thigh and shin bring the ankle where the foot needs it, the knee toward the toes.
  _leg(foot, pose, facing, out) {
    const b = this.bones;
    const leg = this.legs[foot];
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
      setWorldQuaternion(bone, rotation.multiply(this.rest.get(bone).q));
    };
    aim(b.thigh[foot], leg.thighFrame, knee.clone().sub(hip));
    aim(b.shin[foot], leg.shinFrame, ankle.clone().sub(knee));
    setWorldQuaternion(b.foot[foot], turned(pose.yaw, -pose.pitch).multiply(this.rest.get(b.foot[foot]).q));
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
    this.resizer.disconnect();
    this.scene.traverse((object) => {
      if (object.geometry) object.geometry.dispose();
      const materials = Array.isArray(object.material) ? object.material : object.material ? [object.material] : [];
      for (const material of materials) material.dispose();
    });
    if (this.environment) this.environment.dispose();
    this.renderer.dispose();
    // A page gets a few WebGL contexts only: switching back and forth must not use them up.
    this.renderer.forceContextLoss();
    this.canvas.remove();
  }
}
