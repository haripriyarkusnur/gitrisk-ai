import {
  ACESFilmicToneMapping, AdditiveBlending, BackSide, BoxGeometry, BufferGeometry, CanvasTexture, Color, CylinderGeometry, DirectionalLight, Float32BufferAttribute,
  Group, IcosahedronGeometry, Line, LineBasicMaterial, LineDashedMaterial, Mesh, MeshBasicMaterial, MeshPhysicalMaterial, OctahedronGeometry, PMREMGenerator, PerspectiveCamera,
  PointLight, Points, PointsMaterial, Raycaster, Scene, SphereGeometry, Sprite, SpriteMaterial, Timer, TorusGeometry, Vector2, Vector3, WebGLRenderer, WebGLRenderTarget, HalfFloatType,
} from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";

export interface SceneNode { id: string; label: string; kind: string; level: number; main?: boolean; inferred?: boolean }
export interface SceneEdge { source: string; target: string; inferred?: boolean }
export interface SceneOptions {
  nodes: SceneNode[]; edges: SceneEdge[]; layout: "shells" | "layers"; mainColor: string; spin: boolean; labels: Map<string, HTMLElement>;
  onHover: (id: string | null) => void; onSelect?: (id: string) => void; onSlow: () => void;
}
export interface SceneHandle {
  stop: () => void;
  /** Glide to one node, or back to the whole graph. */
  flyTo: (id: string | null) => void;
  /** Light the graph up outward from the change, one step at a time. `onStep` gets null at the end. */
  replay: (onStep: (level: number | null) => void) => void;
  glow: (on: boolean) => void;
}

const BLUE = "#2f6bff", PALE = "#b9ccff";

/** Rings by distance: each node sits on a sphere around the change, near the node that connects it. */
function shells(nodes: SceneNode[], edges: SceneEdge[]): Map<string, Vector3> {
  const place = new Map<string, Vector3>(), directions = new Map<string, Vector3>();
  for (const level of [...new Set(nodes.map((n) => n.level))].sort((a, b) => a - b)) {
    const ring = nodes.filter((n) => n.level === level);
    if (level === 0) {
      ring.forEach((n, i) => place.set(n.id, new Vector3((i - (ring.length - 1) / 2) * 1.6, 0, 0)));
      continue;
    }
    const start = ring.map((n, i) => {
      const y = 1 - (2 * (i + 0.5)) / ring.length, turn = i * 2.39996 + level, flat = Math.sqrt(1 - y * y);
      const spread = new Vector3(Math.cos(turn) * flat, y, Math.sin(turn) * flat);
      const link = edges.find((e) => e.target === n.id && directions.has(e.source));
      return link ? spread.multiplyScalar(0.9).add(directions.get(link.source)!).normalize() : spread;
    });
    for (let step = 0; step < 50; step++) for (const a of start) for (const b of start) {
      if (a === b) continue;
      const gap = a.clone().sub(b), distance = Math.max(gap.length(), 0.05);
      if (distance < 0.9) a.addScaledVector(gap, 0.03 / (distance * distance)).normalize();
    }
    ring.forEach((n, i) => {
      directions.set(n.id, start[i]);
      place.set(n.id, start[i].clone().multiplyScalar(1.2 + level * 2.5).multiply(new Vector3(1.15, 0.85, 1)));
    });
  }
  return place;
}

/** Columns in space: what the focus uses on the left, what depends on it on the right. */
function layers(nodes: SceneNode[]): Map<string, Vector3> {
  const place = new Map<string, Vector3>();
  for (const level of new Set(nodes.map((n) => n.level))) {
    const column = nodes.filter((n) => n.level === level).sort((a, b) => a.id.localeCompare(b.id));
    column.forEach((n, i) => {
      const radius = column.length === 1 ? 0 : 2.3 * Math.sqrt(i + 0.6), turn = i * 2.39996 + 1.2;
      place.set(n.id, new Vector3(level * 5.2, radius * Math.sin(turn), radius * Math.cos(turn)));
    });
  }
  return place;
}

function shape(node: SceneNode): BufferGeometry {
  if (node.main) return new IcosahedronGeometry(0.85, 5);
  if (node.kind === "endpoint") return new OctahedronGeometry(0.5);
  if (node.kind === "table") return new CylinderGeometry(0.42, 0.42, 0.55, 36);
  if (node.kind === "class") return new BoxGeometry(0.66, 0.66, 0.66);
  if (node.kind === "file" || node.kind === "module") return new TorusGeometry(0.36, 0.15, 18, 36);
  return new SphereGeometry(0.42, 36, 24);
}

function glowTexture(): CanvasTexture {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 128;
  const context = canvas.getContext("2d")!, fill = context.createRadialGradient(64, 64, 0, 64, 64, 64);
  fill.addColorStop(0, "rgba(255,255,255,0.9)");
  fill.addColorStop(0.35, "rgba(255,255,255,0.25)");
  fill.addColorStop(1, "rgba(255,255,255,0)");
  context.fillStyle = fill;
  context.fillRect(0, 0, 128, 128);
  return new CanvasTexture(canvas);
}

/** Draws the scene into `host`. Throws where WebGL is unavailable. */
export function startScene(host: HTMLElement, options: SceneOptions): SceneHandle {
  const { nodes, edges, labels } = options;
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const renderer = new WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.toneMapping = ACESFilmicToneMapping;
  const canvas = renderer.domElement;
  canvas.style.cssText = "position:absolute;inset:0;width:100%;height:100%;mask-composite:intersect;mask-image:linear-gradient(90deg,transparent,#000 9%,#000 91%,transparent),linear-gradient(transparent,#000 9%,#000 91%,transparent)";
  canvas.setAttribute("aria-hidden", "true");
  host.prepend(canvas);

  const scene = new Scene(), world = new Group(), camera = new PerspectiveCamera(38, 1, 0.1, 400);
  scene.add(world);
  const generator = new PMREMGenerator(renderer), room = new RoomEnvironment();
  scene.environment = generator.fromScene(room, 0.04).texture;
  scene.environmentIntensity = 0.32;
  const sun = new DirectionalLight("#ffffff", 1.5);
  sun.position.set(6, 10, 8);
  scene.add(sun);

  const place = options.layout === "shells" ? shells(nodes, edges) : layers(nodes);
  const halos = new Map<string, Sprite>(), lines: { line: Line; level: number; opacity: number }[] = [];
  const glow = glowTexture(), meshes = new Map<string, Mesh<BufferGeometry, MeshPhysicalMaterial>>();
  for (const node of nodes) {
    const color = node.main ? options.mainColor : node.kind === "endpoint" || node.kind === "table" ? "#12b8d4" : BLUE;
    const mesh = new Mesh(shape(node), new MeshPhysicalMaterial({
      color, emissive: color, emissiveIntensity: node.main ? 0.5 : 0.28, roughness: 0.28, metalness: 0.1, clearcoat: 1, clearcoatRoughness: 0.15,
      transparent: node.inferred, opacity: node.inferred ? 0.45 : 1,
    }));
    mesh.position.copy(place.get(node.id)!);
    if (node.kind === "class") mesh.rotation.set(0.4, 0.6, 0);
    mesh.userData.id = node.id;
    meshes.set(node.id, mesh);
    world.add(mesh);
    const halo = new Sprite(new SpriteMaterial({ map: glow, color, transparent: true, opacity: node.main ? 0.75 : 0.3, blending: AdditiveBlending, depthWrite: false }));
    halos.set(node.id, halo);
    halo.position.copy(mesh.position);
    halo.scale.setScalar(node.main ? 5 : 2);
    world.add(halo);
    if (node.main) {
      const light = new PointLight(color, 45, 30);
      light.position.copy(mesh.position);
      world.add(light);
    }
  }

  const levelOf = new Map(nodes.map((n) => [n.id, Math.abs(n.level)]));
  const pulses: { sprite: Sprite; from: Vector3; to: Vector3; offset: number }[] = [];
  edges.slice(0, 300).forEach((edge, i) => {
    const from = place.get(edge.source), to = place.get(edge.target);
    if (!from || !to) return;
    const line = new Line(new BufferGeometry().setFromPoints([from, to]), edge.inferred
      ? new LineDashedMaterial({ color: PALE, transparent: true, opacity: 0.45, dashSize: 0.25, gapSize: 0.2 })
      : new LineBasicMaterial({ color: BLUE, transparent: true, opacity: 0.55 }));
    line.computeLineDistances();
    lines.push({ line, level: Math.max(levelOf.get(edge.source)!, levelOf.get(edge.target)!), opacity: edge.inferred ? 0.45 : 0.55 });
    world.add(line);
    if (still || i >= 60) return;
    const sprite = new Sprite(new SpriteMaterial({ map: glow, color: PALE, transparent: true, blending: AdditiveBlending, depthWrite: false }));
    sprite.scale.setScalar(0.55);
    world.add(sprite);
    pulses.push({ sprite, from, to, offset: (i * 0.37) % 1 });
  });

  if (options.layout === "shells") {
    for (const level of new Set(nodes.map((n) => n.level))) {
      if (level === 0) continue;
      const radius = 1.2 + level * 2.5, points = Array.from({ length: 129 }, (_, i) => new Vector3(Math.cos((i / 64) * Math.PI) * radius * 1.15, 0, Math.sin((i / 64) * Math.PI) * radius));
      world.add(new Line(new BufferGeometry().setFromPoints(points), new LineBasicMaterial({ color: BLUE, transparent: true, opacity: 0.2 })));
    }
  }
  const wave = new Line(new BufferGeometry().setFromPoints(Array.from({ length: 129 }, (_, i) => new Vector3(Math.cos((i / 64) * Math.PI) * 1.15, 0, Math.sin((i / 64) * Math.PI)))),
    new LineBasicMaterial({ color: options.mainColor, transparent: true }));
  const shell = new Mesh(new SphereGeometry(1, 48, 32), new MeshBasicMaterial({ color: options.mainColor, transparent: true, side: BackSide, depthWrite: false, blending: AdditiveBlending }));
  wave.visible = shell.visible = false;
  world.add(wave, shell);
  const dust: number[] = [];
  for (let i = 0; i < 260; i++) {
    const direction = new Vector3(Math.sin(i * 12.9) , Math.sin(i * 78.2), Math.sin(i * 37.7)).normalize().multiplyScalar(14 + (i % 17) * 1.4);
    dust.push(direction.x, direction.y, direction.z);
  }
  const dustShape = new BufferGeometry();
  dustShape.setAttribute("position", new Float32BufferAttribute(dust, 3));
  scene.add(new Points(dustShape, new PointsMaterial({ color: PALE, size: 0.07, transparent: true, opacity: 0.5 })));

  // Center the graph, then step back far enough for its size and the shape of the panel.
  const half = new Vector3(1, 1, 1), low = new Vector3(Infinity, Infinity, Infinity), high = low.clone().negate();
  for (const p of place.values()) { low.min(p); high.max(p); }
  if (place.size) { world.position.copy(low).add(high).multiplyScalar(-0.5); half.copy(high).sub(low).multiplyScalar(0.5).addScalar(1); }
  const controls = new OrbitControls(camera, canvas);
  canvas.style.touchAction = "pan-y"; // a vertical swipe still scrolls the page
  Object.assign(controls, { enableDamping: true, enablePan: false, enableZoom: false, autoRotate: options.spin && !still, autoRotateSpeed: 0.9, minPolarAngle: 0.5, maxPolarAngle: 2.4 });
  const home = new Vector3();
  let flown = false, flight: { start: number; fromCamera: Vector3; toCamera: Vector3; fromTarget: Vector3; toTarget: Vector3 } | null = null;
  let composer: EffectComposer | null = null, glowing = false;
  const fit = () => {
    const { clientWidth: width, clientHeight: height } = host;
    if (!width || !height) return;
    renderer.setSize(width, height, false);
    composer?.setSize(width, height);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    const slope = Math.tan((camera.fov * Math.PI) / 360), wide = options.spin ? Math.max(half.x, half.z) : half.x + half.z * 0.3;
    const distance = Math.max((half.y + half.z * 0.3) / slope, wide / (slope * camera.aspect)) * 1.05 + half.z * (options.spin ? 0.3 : 0.5);
    if (flown || flight) return;
    const direction = camera.position.lengthSq() ? camera.position.clone().normalize() : new Vector3(0.22, 0.42, 1).normalize();
    camera.position.copy(direction.multiplyScalar(Math.max(distance, 7)));
    home.copy(camera.position);
    controls.update();
  };
  const resize = new ResizeObserver(fit);
  resize.observe(host);
  fit();

  const raycaster = new Raycaster(), pointer = new Vector2();
  let hovered: string | null = null, pressed = { x: 0, y: 0 };
  const under = (event: PointerEvent) => {
    const box = canvas.getBoundingClientRect();
    pointer.set(((event.clientX - box.left) / box.width) * 2 - 1, 1 - ((event.clientY - box.top) / box.height) * 2);
    raycaster.setFromCamera(pointer, camera);
    return (raycaster.intersectObjects([...meshes.values()])[0]?.object.userData.id as string) ?? null;
  };
  const move = (event: PointerEvent) => {
    const id = under(event);
    if (id === hovered) return;
    hovered = id;
    canvas.style.cursor = id && options.onSelect ? "pointer" : "grab";
    options.onHover(id);
  };
  const leave = () => { hovered = null; options.onHover(null); };
  const press = (event: PointerEvent) => { flight = null; pressed = { x: event.clientX, y: event.clientY }; };
  const click = (event: MouseEvent) => {
    const id = Math.hypot(event.clientX - pressed.x, event.clientY - pressed.y) < 5 ? under(event as PointerEvent) : null;
    if (id) options.onSelect?.(id);
  };
  canvas.addEventListener("pointermove", move);
  canvas.addEventListener("pointerleave", leave);
  canvas.addEventListener("pointerdown", press);
  canvas.addEventListener("click", click);

  const timer = new Timer(), spot = new Vector3(), white = new Color("#ffffff"), dim = new Color("#1d2a52"), main = new Color(options.mainColor);
  const base = new Map([...meshes].map(([id, mesh]) => [id, mesh.material.color.clone()]));
  const last = Math.max(0, ...levelOf.values());
  let replaying: { start: number; step: number; onStep: (level: number | null) => void } | null = null;
  let frames = 0, measuredFrom = 0, lift = 0;
  const crowded = nodes.length > 40;
  const widths = new Map<HTMLElement, number>();
  /** Nearest names win: a name that would cover one already placed fades out until there is room. */
  function placeLabels() {
    const taken: { x: number; y: number; w: number }[] = [];
    const found = nodes.flatMap((node) => {
      const label = labels.get(node.id);
      if (!label) return [];
      const active = node.id === hovered || label.matches(":hover, :focus-visible");
      meshes.get(node.id)!.getWorldPosition(spot);
      const depth = camera.position.distanceTo(spot);
      spot.y -= node.main ? 1.15 : 0.7;
      spot.project(camera);
      const outside = spot.z > 1 || Math.abs(spot.x) > 1 || Math.abs(spot.y) > 1;
      return [{ outside, label, rank: active ? -2 : node.main ? -1 : depth, active, x: ((spot.x + 1) / 2) * host.clientWidth, y: ((1 - spot.y) / 2) * host.clientHeight }];
    });
    found.sort((a, b) => a.rank - b.rank).forEach(({ label, outside, rank, active, x: center, y }, order) => {
      if (!widths.has(label)) widths.set(label, label.offsetWidth);
      const w = widths.get(label)!, x = Math.min(Math.max(center, w / 2 + 4), host.clientWidth - w / 2 - 4);
      const free = taken.every((t) => Math.abs(t.x - x) > (t.w + w) / 2 + 2 || Math.abs(t.y - y) > 20);
      const show = !outside && (rank < 0 || (free && !crowded));
      if (show) taken.push({ x, y, w });
      label.style.transform = `translate(-50%, 0) translate(${x}px, ${y}px)`;
      label.style.opacity = show ? "1" : "0";
      label.style.zIndex = active ? "1000" : String(500 - order);
    });
  }
  function draw() {
    timer.update();
    const time = timer.getElapsed();
    if (flight) {
      const at = still ? 1 : Math.min((time - flight.start) / 1.1, 1), ease = at * at * (3 - 2 * at);
      camera.position.lerpVectors(flight.fromCamera, flight.toCamera, ease);
      controls.target.lerpVectors(flight.fromTarget, flight.toTarget, ease);
      if (at === 1) flight = null;
    }
    // While visiting a node, lift the view so its card does not cover it.
    lift += ((flown ? 0.17 : 0) - lift) * (still ? 1 : 0.06);
    if (lift > 0.001) camera.setViewOffset(host.clientWidth, host.clientHeight, 0, host.clientHeight * lift, host.clientWidth, host.clientHeight);
    else if (camera.view?.enabled) camera.clearViewOffset();
    controls.update();
    // Steps passed since the replay began. Infinity shows everything as usual.
    const reached = replaying ? (time - replaying.start) / 1.25 : Infinity;
    if (replaying) {
      const step = Math.floor(reached), current = replaying;
      wave.visible = shell.visible = !still && reached < last + 0.6;
      const radius = 0.9 + reached * 2.5, fade = Math.max(0, 1 - reached / (last + 0.6));
      wave.scale.setScalar(radius);
      shell.scale.set(radius * 1.15, radius * 0.85, radius);
      (wave.material as LineBasicMaterial).opacity = 0.35 + fade * 0.6;
      shell.material.opacity = 0.015 + fade * 0.035;
      if (reached >= last + 1.2) { replaying = null; wave.visible = shell.visible = false; current.onStep(null); }
      else if (step !== current.step && step <= last) { current.step = step; current.onStep(step); }
    }
    for (const { line, level, opacity } of lines) (line.material as LineBasicMaterial).opacity = reached >= level ? opacity : 0.07;
    for (const pulse of pulses) {
      const at = (time * 0.35 + pulse.offset) % 1;
      pulse.sprite.position.lerpVectors(pulse.from, pulse.to, at);
      pulse.sprite.material.opacity = reached === Infinity ? Math.sin(at * Math.PI) : 0;
    }
    for (const node of nodes) {
      const mesh = meshes.get(node.id)!, active = node.id === hovered || labels.get(node.id)?.matches(":hover, :focus-visible");
      const since = reached - levelOf.get(node.id)!, lit = since >= 0, flash = lit && since < 1 ? 1 - since : 0;
      const size = (active ? 1.3 : 1 + (still ? 0 : flash * 0.5)) * (node.main && !still ? 1 + Math.sin(time * 2) * 0.04 : 1);
      mesh.scale.lerp(spot.setScalar(size), 0.2);
      if (!still && node.kind === "endpoint") mesh.rotation.y = time * 0.6;
      const color = base.get(node.id)!;
      mesh.material.color.copy(lit ? color : dim).lerp(main, flash);
      mesh.material.emissive.copy(active ? white : mesh.material.color);
      mesh.material.emissiveIntensity = (node.main ? 0.5 : 0.28) * (glowing ? 0.55 : 1) * (lit ? 1 : 0.3) + flash * (glowing ? 0.35 : 0.9);
      const halo = halos.get(node.id)!.material;
      halo.color.copy(mesh.material.color);
      halo.opacity = ((node.main ? 0.75 : 0.3) * (glowing ? 0.4 : 1) + flash * 0.4) * (lit ? 1 : 0.1);
    }
    placeLabels();
    if (glowing && composer) composer.render(); else renderer.render(scene, camera);
    // The first frames compile shaders, so they do not count. Very slow devices are spotted within a few frames, others within a second.
    if (!glowing) return;
    if (++frames === 4) measuredFrom = performance.now();
    const spent = performance.now() - measuredFrom;
    if ((frames === 8 && spent > 4 * 90) || (frames === 60 && spent > 56 * 34)) options.onSlow();
  }
  const visible = new IntersectionObserver(([entry]) => { frames = 0; renderer.setAnimationLoop(entry.isIntersecting ? draw : null); });
  visible.observe(host);

  function flyTo(id: string | null) {
    const mesh = id === null ? undefined : meshes.get(id);
    flown = mesh !== undefined;
    controls.autoRotate = options.spin && !still && !flown;
    const toTarget = mesh ? mesh.getWorldPosition(new Vector3()) : new Vector3();
    const toCamera = mesh ? camera.position.clone().sub(controls.target).normalize().multiplyScalar(8.5).add(toTarget) : home.clone();
    flight = { start: timer.getElapsed(), fromCamera: camera.position.clone(), toCamera, fromTarget: controls.target.clone(), toTarget };
  }
  function setGlow(on: boolean) {
    glowing = on;
    frames = 0;
    if (on && !composer) {
      composer = new EffectComposer(renderer, new WebGLRenderTarget(1, 1, { type: HalfFloatType, samples: 4 }));
      composer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
      composer.addPass(new RenderPass(scene, camera));
      composer.addPass(new UnrealBloomPass(new Vector2(256, 256), 0.3, 0.75, 0.3));
      composer.addPass(new OutputPass());
      composer.setSize(host.clientWidth, host.clientHeight);
    }
    // Glow needs a black background. "Screen" blending then lets the panel behind show through.
    scene.background = on ? new Color("#000000") : null;
    canvas.style.mixBlendMode = on ? "screen" : "normal";
  }

  const stop = () => {
    renderer.setAnimationLoop(null);
    visible.disconnect();
    resize.disconnect();
    controls.dispose();
    timer.dispose();
    scene.traverse((item) => {
      const { geometry, material } = item as Mesh;
      geometry?.dispose();
      for (const m of [material].flat()) m?.dispose();
    });
    scene.environment?.dispose();
    room.dispose();
    generator.dispose();
    glow.dispose();
    renderer.dispose();
    renderer.forceContextLoss();
    for (const pass of composer?.passes ?? []) pass.dispose();
    composer?.dispose();
    canvas.remove();
  };
  return { stop, flyTo, glow: setGlow, replay: (onStep) => { replaying = { start: timer.getElapsed(), step: -1, onStep }; } };
}
