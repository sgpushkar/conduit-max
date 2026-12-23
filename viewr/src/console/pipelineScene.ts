import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { CSS2DObject, CSS2DRenderer } from "three/examples/jsm/renderers/CSS2DRenderer.js";
import type { AgentId } from "./contracts";
import type { Retry } from "./PipelineStatus";
import type { SceneEdge, SceneNodeDescriptor } from "./SceneAdapter";

export interface SceneState {
  nodes: SceneNodeDescriptor[];
  edges: SceneEdge[];
  retry?: Retry;
  /** The retried work is on its way back or being redone by the Coder. */
  retrying: boolean;
  retryLabel: string;
}

export interface PipelineScene {
  update(state: SceneState): void;
  dispose(): void;
}

const PIPE_RADIUS = 0.1;
const CENTER = new THREE.Vector3(0, 0.35, -0.7);
const DROP = 1.15; // seconds for one drop of light to travel a pipe

/** Pipes leave and enter the couplings level, so side pipes bend instead of making a corner. */
function pipeCurve(from: THREE.Vector3, to: THREE.Vector3) {
  const reach = new THREE.Vector3((to.x - from.x) / 2, 0, 0);
  return new THREE.CubicBezierCurve3(from, from.clone().add(reach), to.clone().sub(reach), to);
}

function returnCurve(from: Retry["from"], at: Record<AgentId, THREE.Vector3>) {
  const end = at.coder;
  if (from === "coder") { // the Coder's own patch did not apply: a small loop over itself
    return new THREE.CubicBezierCurve3(end, end.clone().add(new THREE.Vector3(2.4, 2, 0)),
      end.clone().add(new THREE.Vector3(-0.2, 2.6, 0)), end);
  }
  const lift = new THREE.Vector3(0, from === "tester" ? 2.7 : 2, 0);
  return new THREE.CubicBezierCurve3(at[from], at[from].clone().add(lift), end.clone().add(lift), end);
}

/** Draws the pipeline into `host`. Throws when the browser cannot create a WebGL context. */
export function createPipelineScene(host: HTMLElement, nodes: SceneNodeDescriptor[], edges: SceneEdge[],
                                    onLost: () => void): PipelineScene {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  const labels = new CSS2DRenderer();
  Object.assign(labels.domElement.style, { position: "absolute", inset: "0", pointerEvents: "none" });
  host.append(renderer.domElement, labels.domElement);

  const css = (value: string) => { // CSS variables to a colour Three.js can read
    host.style.color = value;
    return new THREE.Color(getComputedStyle(host).color);
  };
  const steel = css("var(--border-hover, #551a1e)");
  const accent = css("var(--accent, #e8b4a0)");

  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight(0xffffff, 0x2d1012, 2.2));
  const key = new THREE.DirectionalLight(0xffffff, 2.4);
  key.position.set(-4, 9, 7);
  scene.add(key);

  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 100);
  camera.position.copy(CENTER).add(new THREE.Vector3(0, 6, 13));

  const label = (className: string, position: THREE.Vector3, alignTop: boolean) => {
    const element = document.createElement("div");
    element.className = className;
    const object = new CSS2DObject(element);
    object.position.copy(position);
    object.center.set(0.5, alignTop ? 0 : 1);
    scene.add(object);
    return object;
  };
  const metal = (color: THREE.Color) => new THREE.MeshStandardMaterial({ color, roughness: 0.38, metalness: 0.35 });
  const pipe = (curve: THREE.Curve<THREE.Vector3>, material: THREE.Material) => {
    const mesh = new THREE.Mesh(new THREE.TubeGeometry(curve, 48, PIPE_RADIUS, 12), material);
    scene.add(mesh);
    return mesh;
  };

  const at = Object.fromEntries(nodes.map(n => [n.agent_id, new THREE.Vector3(...n.position)])) as Record<AgentId, THREE.Vector3>;

  const barrel = new THREE.CylinderGeometry(0.34, 0.34, 0.52, 40).rotateZ(Math.PI / 2);
  const flange = new THREE.CylinderGeometry(0.44, 0.44, 0.1, 40).rotateZ(Math.PI / 2);
  const flangeMetal = metal(steel);
  const couplings = nodes.map(node => {
    const material = metal(steel.clone());
    const body = new THREE.Mesh(barrel, material);
    body.position.copy(at[node.agent_id]);
    for (const side of [-0.3, 0.3]) {
      const ring = new THREE.Mesh(flange, flangeMetal);
      ring.position.x = side;
      body.add(ring);
    }
    scene.add(body);
    // The side branch sits behind the main pipe, so its text goes above it.
    const behind = node.position[2] < 0;
    const text = label("map-label", at[node.agent_id].clone().add(new THREE.Vector3(0, behind ? 0.6 : -0.6, 0)), !behind);
    const [name, status, summary] = ["b", "span", "small"].map(tag => text.element.appendChild(document.createElement(tag)));
    name.textContent = node.label;
    return { material, status, summary };
  });

  const pipes = edges.map(edge => {
    const curve = pipeCurve(at[edge.from], at[edge.to]);
    const material = metal(steel.clone());
    pipe(curve, material);
    return { curve, material };
  });

  const returnMetal = metal(accent.clone());
  const returns = (["coder", "reviewer", "tester"] as const).map(from => {
    const curve = returnCurve(from, at);
    const mesh = pipe(curve, returnMetal);
    const text = label("map-label map-retry", curve.getPoint(0.5).add(new THREE.Vector3(0, 0.2, 0)), false);
    return { from, curve, mesh, text };
  });

  const drop = new THREE.Mesh(new THREE.SphereGeometry(PIPE_RADIUS * 1.9, 24, 16), new THREE.MeshBasicMaterial({ color: 0xfff4f1 }));
  scene.add(drop);

  let flow: THREE.Curve<THREE.Vector3> | undefined;
  let running: THREE.MeshStandardMaterial[] = [];

  const draw = (ms = 0) => {
    const t = ms / 1000;
    drop.visible = !!flow;
    flow?.getPointAt((t / DROP) % 1, drop.position);
    for (const material of running) material.emissiveIntensity = 0.45 + 0.3 * Math.sin(t * 4);
    renderer.render(scene, camera);
    labels.render(scene, camera);
  };

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.copy(CENTER);
  controls.enableZoom = controls.enablePan = false; // the wheel and touch keep scrolling the page
  controls.minAzimuthAngle = -0.6;
  controls.maxAzimuthAngle = 0.6;
  controls.minPolarAngle = 0.6;
  controls.maxPolarAngle = 1.4;
  renderer.domElement.style.touchAction = "pan-x pan-y";
  controls.addEventListener("change", () => draw(performance.now()));

  const resize = new ResizeObserver(() => {
    const { clientWidth: width, clientHeight: height } = host;
    if (!width || !height) return;
    renderer.setSize(width, height);
    labels.setSize(width, height);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    // Move back until the whole pipeline fits, keeping the angle the user chose.
    const halfHeight = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
    const distance = Math.max(7.8 / (halfHeight * camera.aspect), 3.5 / halfHeight);
    camera.position.sub(CENTER).setLength(distance).add(CENTER);
    controls.update();
    draw(performance.now());
  });
  resize.observe(host);

  const lost = (event: Event) => { event.preventDefault(); onLost(); };
  renderer.domElement.addEventListener("webglcontextlost", lost);

  return {
    update(state) {
      running = [];
      state.nodes.forEach((node, i) => {
        const { material, status, summary } = couplings[i];
        const idle = ["unvisited", "queued", "skipped", "unavailable"].includes(node.status);
        const color = idle ? steel : css(node.color);
        material.color.copy(color);
        material.emissive.copy(color);
        material.emissiveIntensity = idle ? 0 : 0.35;
        if (node.pulse) running.push(material);
        status.textContent = node.status;
        status.style.color = node.color;
        summary.textContent = node.summary;
      });
      flow = undefined;
      state.edges.forEach((edge, i) => {
        const { curve, material } = pipes[i];
        const color = edge.state === "idle" ? steel : edge.state === "active" ? accent : css("var(--emerald, #4ade9b)");
        material.color.copy(color);
        material.emissive.copy(color);
        material.emissiveIntensity = edge.state === "idle" ? 0 : 0.25;
        if (edge.state === "active") flow = curve;
      });
      for (const { from, curve, mesh, text } of returns) {
        mesh.visible = text.visible = state.retry?.from === from;
        text.element.textContent = state.retryLabel;
        if (mesh.visible && state.retrying) flow = curve;
      }
      draw(performance.now());
      renderer.setAnimationLoop(flow || running.length ? draw : null); // a finished run costs no frames
    },
    dispose() {
      renderer.setAnimationLoop(null);
      renderer.domElement.removeEventListener("webglcontextlost", lost);
      resize.disconnect();
      controls.dispose();
      scene.traverse(object => {
        if (!(object instanceof THREE.Mesh)) return;
        object.geometry.dispose();
        object.material.dispose();
      });
      renderer.dispose();
      renderer.forceContextLoss();
      host.replaceChildren();
    },
  };
}
