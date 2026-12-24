import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { CSS2DObject, CSS2DRenderer } from "three/examples/jsm/renderers/CSS2DRenderer.js";
import type { Step } from "../components/AgentWork";
import { screenLines, stepOf, Tone } from "./agentScreens";
import type { AgentId } from "./contracts";
import type { Retry } from "./PipelineStatus";
import type { SceneEdge, SceneNodeDescriptor } from "./SceneAdapter";

export interface SceneState {
  nodes: SceneNodeDescriptor[];
  edges: SceneEdge[];
  steps: Step[];
  /** The agent to look at, "all" for everyone, or null to follow whoever is working. */
  picked: AgentId | "all" | null;
  retry?: Retry;
  /** The retried work is on its way back or being redone by the Coder. */
  retrying: boolean;
  retryLabel: string;
}

export interface PipelineScene {
  update(state: SceneState): void;
  /** Moves closer (above 1) or further away (below 1). */
  zoom(factor: number): void;
  resetZoom(): void;
  dispose(): void;
}

const CENTER = new THREE.Vector3(0, 0.7, -0.9);
const DROP = 1.15; // seconds for the work to travel to the next agent
const LINGER = 1.8; // seconds to stay with an agent's result before following the work on
const SCREEN = { width: 1.6, height: 1.1, pixels: 900 };
const LINES_PER_SECOND = 9;

/** Tracks leave and enter the stations level, so the side branch bends instead of making a corner. */
function track(from: THREE.Vector3, to: THREE.Vector3) {
  const reach = new THREE.Vector3((to.x - from.x) / 2, 0, 0);
  return new THREE.CubicBezierCurve3(from, from.clone().add(reach), to.clone().sub(reach), to);
}

function returnCurve(from: Retry["from"], at: Record<AgentId, THREE.Vector3>) {
  const behind = new THREE.Vector3(0, 0, -0.6); // so the line never crosses a screen
  const start = at[from].clone().add(behind), end = at.coder.clone().add(behind);
  if (from === "coder") { // the Coder's own patch did not apply: a small loop over itself
    return new THREE.CubicBezierCurve3(end, end.clone().add(new THREE.Vector3(2.4, 3.4, 0)),
      end.clone().add(new THREE.Vector3(-0.2, 4, 0)), end);
  }
  const lift = new THREE.Vector3(0, from === "tester" ? 3.9 : 3.4, 0);
  return new THREE.CubicBezierCurve3(start, start.clone().add(lift), end.clone().add(lift), end);
}

/** Draws the agents at work into `host`. Throws when the browser cannot create a WebGL context. */
export function createPipelineScene(host: HTMLElement, nodes: SceneNodeDescriptor[], edges: SceneEdge[],
  onLost: () => void, onPick: (agent: AgentId | "all") => void): PipelineScene {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  const labels = new CSS2DRenderer();
  Object.assign(labels.domElement.style, { position: "absolute", inset: "0", pointerEvents: "none" });
  host.append(renderer.domElement, labels.domElement);

  const cssText = (value: string) => { // CSS variables to a colour a canvas can use
    host.style.color = value;
    return getComputedStyle(host).color;
  };
  const css = (value: string) => new THREE.Color(cssText(value));
  const steel = css("var(--border-hover, #551a1e)");
  const accent = css("var(--accent, #e8b4a0)");
  const green = css("var(--emerald, #4ade9b)");
  const amber = css("var(--amber, #f5c04a)");
  const red = css("var(--crimson, #ff6b4a)");
  const ink: Record<Tone, string> = {
    plain: cssText("var(--fg-main, #f5e9e6)"), dim: cssText("var(--fg-dim, #957775)"),
    good: cssText("var(--emerald, #4ade9b)"), warn: cssText("var(--amber, #f5c04a)"), bad: cssText("var(--crimson, #ff6b4a)"),
  };
  const paper = cssText("var(--bg-input, #0f0708)");
  const mono = getComputedStyle(host).getPropertyValue("--font-mono") || "monospace";
  const sans = getComputedStyle(host).fontFamily || "sans-serif";

  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight(0xffffff, 0x2d1012, 2.2));
  const key = new THREE.DirectionalLight(0xffffff, 2.4);
  key.position.set(-4, 9, 7);
  scene.add(key);

  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 100);
  camera.position.copy(CENTER).add(new THREE.Vector3(0, 5.4, 13));

  const label = (className: string, position: THREE.Vector3, alignTop: boolean) => {
    const element = document.createElement("div");
    element.className = className;
    const object = new CSS2DObject(element);
    object.position.copy(position);
    object.center.set(0.5, alignTop ? 0 : 1);
    scene.add(object);
    return object;
  };
  const metal = (color: THREE.Color) => new THREE.MeshStandardMaterial({ color: color.clone(), roughness: 0.42, metalness: 0.3 });
  const tube = (curve: THREE.Curve<THREE.Vector3>, material: THREE.Material, radius: number) => {
    const mesh = new THREE.Mesh(new THREE.TubeGeometry(curve, 48, radius, 8), material);
    scene.add(mesh);
    return mesh;
  };
  const at = Object.fromEntries(nodes.map(n => [n.agent_id, new THREE.Vector3(...n.position)])) as Record<AgentId, THREE.Vector3>;
  const glow = (material: THREE.MeshStandardMaterial, color: THREE.Color, strength: number) => {
    material.color.copy(color);
    material.emissive.copy(color);
    material.emissiveIntensity = strength;
  };

  const stations = nodes.map((node, index) => {
    const id = node.agent_id;
    const group = new THREE.Group();
    group.position.copy(at[id]);
    group.userData.agent = id;
    scene.add(group);
    const add = (parent: THREE.Object3D, geometry: THREE.BufferGeometry, material: THREE.Material, x: number, y: number, z: number) => {
      const mesh = new THREE.Mesh(geometry, material);
      mesh.position.set(x, y, z);
      parent.add(mesh);
      return mesh;
    };
    const base = metal(steel), skin = metal(steel), light = metal(steel), dark = metal(new THREE.Color(0x2a1416));

    add(group, new THREE.CylinderGeometry(1.12, 1.16, 0.07, 48).scale(1, 1, 0.62), dark, 0, 0, 0);
    add(group, new THREE.TorusGeometry(1.13, 0.025, 8, 64).rotateX(Math.PI / 2).scale(1, 1, 0.62), base, 0, 0.04, 0);

    // The robot stands beside its screen.
    const robot = new THREE.Group();
    robot.position.set(-0.82, 0.05, 0.12);
    robot.rotation.y = 0.45;
    group.add(robot);
    add(robot, new THREE.CapsuleGeometry(0.17, 0.26, 6, 20), skin, 0, 0.36, 0);
    const head = new THREE.Group();
    head.position.y = 0.82;
    robot.add(head);
    add(head, new THREE.CapsuleGeometry(0.15, 0.12, 6, 20).rotateZ(Math.PI / 2), skin, 0, 0, 0);
    add(head, new THREE.CapsuleGeometry(0.095, 0.12, 6, 16).rotateZ(Math.PI / 2), dark, 0, 0, 0.075);
    for (const side of [-0.065, 0.065]) add(head, new THREE.SphereGeometry(0.03, 12, 10), light, side, 0, 0.165);
    const arms = [-1, 1].map(side => {
      const arm = new THREE.Group();
      arm.position.set(side * 0.22, 0.52, 0);
      robot.add(arm);
      add(arm, new THREE.CapsuleGeometry(0.05, 0.24, 4, 12), skin, 0, -0.14, 0);
      return arm;
    });

    // The screen shows the real findings, patch, review or checks.
    const canvas = document.createElement("canvas");
    canvas.width = SCREEN.pixels;
    canvas.height = Math.round(SCREEN.pixels * SCREEN.height / SCREEN.width);
    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.anisotropy = renderer.capabilities.getMaxAnisotropy();
    const screen = new THREE.Group();
    screen.position.set(0.24, 0.86, -0.12);
    screen.rotation.x = -0.24;
    group.add(screen);
    add(screen, new THREE.BoxGeometry(SCREEN.width + 0.08, SCREEN.height + 0.08, 0.06), base, 0, 0, -0.035);
    add(screen, new THREE.PlaneGeometry(SCREEN.width, SCREEN.height), new THREE.MeshBasicMaterial({ map: texture, toneMapped: false }), 0, 0, 0);
    add(group, new THREE.CylinderGeometry(0.04, 0.04, 0.4, 12), dark, 0.24, 0.2, -0.16);

    // Each agent has its own tool. `work` moves it only while that agent is working.
    let work: (t: number) => void = () => {};
    let rest = () => {};
    let lamps: THREE.MeshStandardMaterial[] = [];
    if (id === "scanner") {
      const beam = add(screen, new THREE.BoxGeometry(SCREEN.width, 0.025, 0.03), light, 0, 0, 0.03);
      const wash = add(screen, new THREE.PlaneGeometry(SCREEN.width, 0.24),
        new THREE.MeshBasicMaterial({ color: accent, transparent: true, opacity: 0.16, depthWrite: false }), 0, 0, 0.02);
      work = t => { beam.visible = wash.visible = true; beam.position.y = wash.position.y = Math.sin(t * 1.8) * (SCREEN.height / 2 - 0.12); };
      rest = () => { beam.visible = wash.visible = false; };
    } else if (id === "reviewer") {
      const lens = new THREE.Group();
      screen.add(lens);
      add(lens, new THREE.TorusGeometry(0.17, 0.022, 10, 36), light, 0, 0, 0);
      add(lens, new THREE.CapsuleGeometry(0.022, 0.2, 4, 10).rotateZ(0.75), light, 0.21, -0.22, 0);
      work = t => lens.position.set(Math.sin(t * 1.5) * 0.5, 0.3 - ((t * 0.16) % 0.6), 0.09);
      rest = () => lens.position.set(0.68, -0.42, 0.09);
    } else if (id === "coder") {
      const keys = add(group, new THREE.BoxGeometry(0.62, 0.04, 0.24), base, -0.5, 0.34, 0.5);
      keys.rotation.y = 0.45;
      robot.position.set(-0.78, 0.05, 0.16);
      work = t => arms.forEach((arm, i) => { arm.rotation.x = -1.05 + Math.sin(t * 13 + i * 2.1) * 0.16; });
      rest = () => arms.forEach(arm => { arm.rotation.x = -0.2; });
    } else if (id === "tester") {
      const mount = add(group, new THREE.BoxGeometry(1.1, 0.06, 0.16), dark, 0.24, 0.13, 0.46);
      lamps = [0, 1, 2, 3, 4, 5].map(i => {
        const lamp = metal(steel);
        add(mount, new THREE.SphereGeometry(0.06, 16, 12), lamp, -0.42 + i * 0.17, 0.08, 0);
        return lamp;
      });
      work = t => lamps.forEach((lamp, i) => glow(lamp, accent, 0.15 + 0.6 * Math.max(0, Math.sin(t * 4 - i * 0.8))));
    } else if (id === "repo_analyzer") {
      const pages = [0, 1, 2, 3].map(i => add(group, new THREE.BoxGeometry(0.4, 0.03, 0.3), i % 2 ? base : skin, 0.3, 0.1 + i * 0.05, 0.42));
      work = t => pages.forEach((page, i) => { page.position.y = 0.12 + i * 0.05 + Math.max(0, Math.sin(t * 3 - i * 0.7)) * 0.16; });
      rest = () => pages.forEach((page, i) => { page.position.y = 0.1 + i * 0.05; });
    } else { // the two server agents work at a rack
      for (let i = 0; i < 3; i++) {
        add(group, new THREE.BoxGeometry(0.5, 0.12, 0.26), dark, 0.3, 0.12 + i * 0.14, 0.4);
        add(group, new THREE.SphereGeometry(0.022, 10, 8), light, 0.48, 0.12 + i * 0.14, 0.54);
      }
    }

    // The side branch sits behind the others, so its text goes above it.
    const behind = node.position[2] < 0;
    const text = label("map-label", at[id].clone().add(behind ? new THREE.Vector3(0, 1.62, 0) : new THREE.Vector3(0, -0.05, 0.85)), !behind);
    const [name, status, summary] = ["b", "span", "small"].map(tag => text.element.appendChild(document.createElement(tag)));
    name.textContent = node.label;

    const station = {
      id, group, base, skin, light, text, status, summary, running: false, step: undefined as Step | undefined,
      shown: "", revealFrom: 0, drawn: -1, total: 0,
      move(t: number) {
        if (!station.running) return;
        work(t);
        const phase = t + index;
        head.rotation.y = 0.35 + Math.sin(phase * 1.7) * 0.3;
        head.position.y = 0.82 + Math.sin(phase * 3.4) * 0.012;
        if (id !== "coder") arms[1].rotation.x = -0.9 + Math.sin(phase * 2.6) * 0.35;
        light.emissiveIntensity = 0.8 + 0.4 * Math.sin(t * 4);
        base.emissiveIntensity = 0.45 + 0.25 * Math.sin(t * 4);
      },
      settle() { // still, once the work is done or before it starts
        head.rotation.y = 0;
        arms.forEach(arm => { arm.rotation.x = 0; });
        rest();
        const checks = station.step?.evidence?.kind === "checks" ? station.step.evidence.checks : [];
        lamps.forEach((lamp, i) => {
          const result = checks[i]?.status;
          glow(lamp, !result ? steel : result === "passed" ? green : result === "failed" ? red : amber, result ? 0.6 : 0);
        });
      },
      /** Writes the title at once and the evidence line by line. Returns true while there is more to write. */
      write(t: number) {
        const upTo = Math.min(station.total, Math.floor(Math.max(0, t - station.revealFrom) * LINES_PER_SECOND));
        if (upTo !== station.drawn) {
          station.drawn = upTo;
          station.total = paint(canvas, station.step, upTo);
          texture.needsUpdate = true;
        }
        return station.drawn < station.total;
      },
    };
    return station;
  });

  function paint(canvas: HTMLCanvasElement, step: Step | undefined, upTo: number) {
    const ctx = canvas.getContext("2d")!;
    const margin = 44, width = canvas.width - margin * 2;
    ctx.fillStyle = paper;
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    const wrap = (text: string, most: number) => {
      const lines: string[] = [];
      let rest = text.replace(/\s+$/, "");
      while (rest && lines.length < most) {
        let end = rest.length;
        while (end > 1 && ctx.measureText(rest.slice(0, end)).width > width) end--;
        const space = rest.lastIndexOf(" ", end);
        if (end < rest.length && space > end / 2) end = space;
        const last = lines.length === most - 1 && end < rest.length;
        lines.push(last ? `${rest.slice(0, end - 1)}…` : rest.slice(0, end));
        rest = rest.slice(end).trimStart();
      }
      return lines;
    };
    const waiting = !step || step.status === "waiting" || step.status === "skipped";
    ctx.textBaseline = "top";
    ctx.font = `600 42px ${sans}`;
    ctx.fillStyle = waiting ? ink.dim : step.status === "problem" || step.status === "stopped" ? ink.warn : ink.plain;
    let y = margin;
    for (const line of wrap(step?.title ?? "", 3)) { ctx.fillText(line, margin, y); y += 50; }
    y += 20;
    const rows = screenLines(step).flatMap(line => {
      ctx.font = line.mono ? `500 28px ${mono}` : `400 30px ${sans}`;
      return wrap(line.text, line.mono ? 1 : step?.evidence?.kind === "text" ? 9 : 2).map(text => ({ ...line, text, font: ctx.font }));
    }).slice(0, Math.floor((canvas.height - margin - y) / 38));
    for (const row of rows.slice(0, upTo)) {
      ctx.font = row.font;
      ctx.fillStyle = ink[row.tone];
      ctx.fillText(row.text, margin, y);
      y += 38;
    }
    return rows.length;
  }

  const tracks = edges.map(edge => {
    const curve = track(at[edge.from], at[edge.to]);
    const material = metal(steel);
    tube(curve, material, 0.03);
    return { curve, material };
  });
  const returnMetal = metal(accent);
  glow(returnMetal, accent, 0.3);
  const returns = (["coder", "reviewer", "tester"] as const).map(from => {
    const curve = returnCurve(from, at);
    const mesh = tube(curve, returnMetal, 0.03);
    const text = label("map-label map-retry", curve.getPoint(0.5).add(new THREE.Vector3(0, 0.15, 0)), false);
    return { from, curve, mesh, text };
  });

  // The work itself, handed from one agent to the next.
  const parcel = new THREE.Mesh(new THREE.BoxGeometry(0.17, 0.13, 0.13), new THREE.MeshBasicMaterial({ color: 0xfff4f1 }));
  scene.add(parcel);
  let flow: THREE.Curve<THREE.Vector3> | undefined;

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.copy(CENTER);
  controls.enableZoom = controls.enablePan = false; // plain scrolling still moves the page; see zoomBy
  controls.minAzimuthAngle = -0.6;
  controls.maxAzimuthAngle = 0.6;
  controls.minPolarAngle = 0.6;
  controls.maxPolarAngle = 1.4;
  renderer.domElement.style.touchAction = "pan-x pan-y";

  let focus: AgentId | null = null; // null looks at everyone
  let next: AgentId | null = null;
  let moveAt = 0;
  let looping = false;
  let last = 0;

  let zoom = 1; // 1 fits what the camera looks at
  const shift = new THREE.Vector3(); // how far zooming at the pointer moved the view off its centre

  const halfHeight = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
  /** How far away the camera must be to fit one agent, or everyone. */
  const fit = (one: boolean) => one
    ? Math.max(1.35 / (halfHeight * camera.aspect), 1 / halfHeight)
    : Math.max(8.7 / (halfHeight * camera.aspect), 3.3 / halfHeight);
  const aim = () => ({
    target: (focus ? at[focus].clone().add(new THREE.Vector3(0.05, 0.72, 0)) : CENTER.clone()).add(shift),
    distance: fit(!!focus) / zoom,
  });
  /** Moves the camera towards what it should look at, keeping the angle the user chose. True until it is there. */
  const glide = (share: number) => {
    const { target, distance } = aim();
    const offset = camera.position.clone().sub(controls.target);
    const away = target.distanceTo(controls.target) + Math.abs(distance - offset.length());
    const step = away < 0.01 ? 1 : share;
    controls.target.lerp(target, step);
    camera.position.copy(controls.target).add(offset.setLength(THREE.MathUtils.lerp(offset.length(), distance, step)));
    controls.update();
    return step < 1;
  };
  const resetZoom = () => { zoom = 1; shift.set(0, 0, 0); };
  const markFocus = () => {
    resetZoom();
    for (const { id, text } of stations) text.element.classList.toggle("focused", id === focus);
    host.classList.toggle("close", !!focus);
  };

  const render = () => { renderer.render(scene, camera); labels.render(scene, camera); };
  const draw = (ms: number) => {
    const t = ms / 1000;
    const passed = Math.min(0.25, Math.max(0, t - last));
    last = t;
    let busy = !!flow;
    if (next !== focus) {
      busy = true;
      if (t >= moveAt) { focus = next; markFocus(); }
    }
    parcel.visible = !!flow;
    flow?.getPointAt((t / DROP) % 1, parcel.position);
    parcel.position.y += 0.12;
    parcel.rotation.y = t * 2;
    for (const station of stations) {
      station.move(t);
      busy = station.write(t) || station.running || busy;
    }
    busy = glide(1 - Math.exp(-passed * 5)) || busy;
    render();
    if (!busy) { renderer.setAnimationLoop(null); looping = false; } // a finished run costs no frames
  };
  const wake = () => {
    if (looping) return;
    looping = true;
    last = performance.now() / 1000;
    renderer.setAnimationLoop(draw);
  };
  controls.addEventListener("change", () => { if (!looping) render(); });

  /** Zooms towards a point on the page, or the middle of the view. The view then stays there instead of following the work. */
  const zoomBy = (factor: number, x?: number, y?: number) => {
    const { target, distance } = aim();
    const base = fit(!!focus);
    const to = THREE.MathUtils.clamp(zoom * factor, 0.7, base / fit(true) * 1.8);
    if (x !== undefined && y !== undefined) {
      const box = renderer.domElement.getBoundingClientRect();
      const up = halfHeight * distance;
      const under = new THREE.Vector3((x - box.left) / box.width * 2 - 1, 1 - (y - box.top) / box.height * 2, 0)
        .multiply(new THREE.Vector3(up * camera.aspect, up, 0)).applyQuaternion(camera.quaternion);
      shift.add(under.multiplyScalar(1 - zoom / to)); // keeps that point where it is on the page
    }
    zoom = to;
    shift.clampLength(0, Math.max(0, 1 - 1 / zoom) * base * halfHeight * Math.max(1, camera.aspect));
    onPick(focus ?? "all");
    wake();
  };
  const wheel = (event: WheelEvent) => { // browsers report a trackpad pinch as Ctrl + scroll
    if (!event.ctrlKey && !event.metaKey) return;
    event.preventDefault();
    const pixels = event.deltaY * (event.deltaMode ? 33 : 1);
    zoomBy(Math.exp(-THREE.MathUtils.clamp(pixels, -25, 25) * 0.01), event.clientX, event.clientY);
  };
  let gap = 0; // between two fingers
  const pinch = (event: TouchEvent) => {
    if (event.touches.length !== 2) { gap = 0; return; }
    event.preventDefault();
    const [a, b] = event.touches;
    const now = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
    if (gap && now) zoomBy(now / gap, (a.clientX + b.clientX) / 2, (a.clientY + b.clientY) / 2);
    gap = now;
  };
  renderer.domElement.addEventListener("wheel", wheel, { passive: false });
  const touches = ["touchstart", "touchmove", "touchend", "touchcancel"] as const;
  for (const type of touches) renderer.domElement.addEventListener(type, pinch, { passive: false });

  // A click on a station looks at it. A drag turns the view instead.
  const down = new THREE.Vector2();
  const press = (event: PointerEvent) => { down.set(event.clientX, event.clientY); };
  const pick = (event: MouseEvent) => {
    if (down.distanceTo(new THREE.Vector2(event.clientX, event.clientY)) > 5) return;
    const box = renderer.domElement.getBoundingClientRect();
    const ray = new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2((event.clientX - box.left) / box.width * 2 - 1, 1 - (event.clientY - box.top) / box.height * 2), camera);
    let hit: THREE.Object3D | null = ray.intersectObjects(stations.map(s => s.group))[0]?.object ?? null;
    while (hit && !hit.userData.agent) hit = hit.parent;
    if (hit) { resetZoom(); onPick(hit.userData.agent); }
  };
  renderer.domElement.addEventListener("pointerdown", press);
  renderer.domElement.addEventListener("click", pick);

  const resize = new ResizeObserver(() => {
    const { clientWidth: width, clientHeight: height } = host;
    if (!width || !height) return;
    renderer.setSize(width, height);
    labels.setSize(width, height);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    glide(1);
    render();
  });
  resize.observe(host);

  const lost = (event: Event) => { event.preventDefault(); onLost(); };
  renderer.domElement.addEventListener("webglcontextlost", lost);

  let started = false;
  return {
    zoom: zoomBy,
    resetZoom() { resetZoom(); wake(); },
    update(state) {
      const now = performance.now() / 1000;
      state.nodes.forEach((node, i) => {
        const station = stations[i];
        const idle = ["unvisited", "queued", "skipped", "unavailable"].includes(node.status);
        const color = idle ? steel : css(node.color);
        glow(station.base, color, idle ? 0 : 0.35);
        glow(station.light, idle ? steel : color, idle ? 0 : 0.9);
        station.skin.color.copy(idle ? steel : accent);
        station.status.textContent = node.status;
        station.status.style.color = node.color;
        station.summary.textContent = node.summary;
        station.running = node.pulse;
        station.step = stepOf(state.steps, node.agent_id);
        const content = JSON.stringify([station.step?.status, station.step?.title, station.step?.evidence]);
        if (content !== station.shown) {
          station.shown = content;
          station.revealFrom = now;
          station.drawn = -1;
        }
        if (!station.running) station.settle();
      });
      flow = undefined;
      state.edges.forEach((edge, i) => {
        const { curve, material } = tracks[i];
        glow(material, edge.state === "idle" ? steel : edge.state === "active" ? accent : green, edge.state === "idle" ? 0 : 0.3);
        if (edge.state === "active") flow = curve;
      });
      for (const { from, curve, mesh, text } of returns) {
        mesh.visible = text.visible = state.retry?.from === from;
        text.element.textContent = state.retryLabel;
        if (mesh.visible && state.retrying) flow = curve;
      }

      const wanted = state.picked === "all" ? null : state.picked ?? state.nodes.find(n => n.pulse)?.agent_id ?? null;
      if (wanted !== next) {
        // When following, stay long enough to read what the agent just produced.
        if (next === focus) moveAt = state.picked || !focus || !started ? now : now + LINGER;
        if (state.picked) moveAt = now;
        next = wanted;
      }
      started = true;
      wake();
    },
    dispose() {
      renderer.setAnimationLoop(null);
      renderer.domElement.removeEventListener("webglcontextlost", lost);
      renderer.domElement.removeEventListener("wheel", wheel);
      for (const type of touches) renderer.domElement.removeEventListener(type, pinch);
      renderer.domElement.removeEventListener("pointerdown", press);
      renderer.domElement.removeEventListener("click", pick);
      resize.disconnect();
      controls.dispose();
      scene.traverse(object => {
        if (!(object instanceof THREE.Mesh)) return;
        object.geometry.dispose();
        object.material.map?.dispose();
        object.material.dispose();
      });
      renderer.dispose();
      renderer.forceContextLoss();
      host.replaceChildren();
    },
  };
}
