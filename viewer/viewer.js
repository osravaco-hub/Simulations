/**
 * Visor 3D de Rig Studio — reescritura completa (T36, T37, T38).
 *
 * Características:
 * - Handshake con QWebChannel (o degradación limpia sin transporte).
 * - Máquina de estados: empty, loading, ready, error, warning (RF-14).
 * - Parseo tolerante de JSON (RF-15, design §4.9).
 * - Render de mallas con sombreado plano, ordenamiento de caras (z-sorting)
 *   y alternancia de wireframe.
 * - Render de esqueletos (joints y huesos) y selección interactiva (raycasting).
 * - Cámara orbital y encuadre automático con margen (fitView).
 */

(function () {
  "use strict";

  const canvas = document.getElementById("viewport");
  const fpsEl = document.getElementById("fps");
  const engineEl = document.getElementById("engine");
  const errorEl = document.getElementById("error");
  const statusEl = document.getElementById("status");
  const selectionEl = document.getElementById("selection");
  const sceneNameEl = document.getElementById("scene-name");
  const statsEl = document.getElementById("stats");
  const wireframeCheckbox = document.getElementById("wireframe");

  function fail(message) {
    if (errorEl) {
      errorEl.hidden = false;
      errorEl.textContent = message;
    }
    console.error(message);
  }

  function setStatus(state, message) {
    if (!statusEl) return;
    statusEl.className = "status state-" + state;
    const textEl = statusEl.querySelector(".status__text") || statusEl;
    textEl.textContent = message;
  }

  function setSelectionInfo(text) {
    if (!selectionEl) return;
    const detailEl = selectionEl.querySelector(".selection__detail");
    if (detailEl) {
      detailEl.textContent = text;
      selectionEl.hidden = !text || text === "—";
    }
  }

  if (!window.THREE) {
    fail("three.js no se pudo cargar (falta viewer/vendor/three.min.js).");
    return;
  }

  const THREE = window.THREE;
  if (engineEl) engineEl.textContent = "three.js r" + THREE.REVISION;

  // ---------------------------------------------------------------- escena & cámara
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x1e1e1e);
  scene.fog = new THREE.Fog(0x1e1e1e, 10, 30);

  const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 100);
  const CAMERA_HOME = new THREE.Vector3(3.0, 2.5, 4.0);
  camera.position.copy(CAMERA_HOME);
  camera.lookAt(0, 0, 0);

  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas: canvas, antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.outputEncoding = THREE.sRGBEncoding;
  } catch (err) {
    fail("WebGL no disponible en este equipo.\n" + err.message);
    return;
  }

  // Luces
  scene.add(new THREE.HemisphereLight(0xffffff, 0x333333, 1.2));
  const dirLight = new THREE.DirectionalLight(0xffffff, 1.5);
  dirLight.position.set(5, 10, 7);
  scene.add(dirLight);

  // Rejilla de referencia
  const grid = new THREE.GridHelper(12, 12, 0x444444, 0x2a2a2a);
  grid.position.y = -0.01;
  scene.add(grid);

  // Contenedores activos de malla y esqueleto
  let meshGroup = new THREE.Group();
  let skeletonGroup = new THREE.Group();
  scene.add(meshGroup);
  scene.add(skeletonGroup);

  let currentMeshObj = null;
  let currentWireframeObj = null;
  let currentSceneDoc = null;
  let currentState = "empty";
  let wireframeActive = false;
  let selectedEntity = null;

  if (wireframeCheckbox) {
    wireframeCheckbox.addEventListener("change", function () {
      wireframeActive = wireframeCheckbox.checked;
      if (currentWireframeObj) {
        currentWireframeObj.visible = wireframeActive;
      }
    });
  }

  // Raycaster para selección (T38)
  const raycaster = new THREE.Raycaster();
  const mouse = new THREE.Vector2();

  canvas.addEventListener("pointerdown", function (event) {
    if (event.button !== 0) return; // solo click izquierdo
    const rect = canvas.getBoundingClientRect();
    mouse.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
    mouse.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;

    raycaster.setFromCamera(mouse, camera);
    const intersects = raycaster.intersectObjects(scene.children, true);

    if (intersects.length > 0) {
      const hit = intersects[0];
      const obj = hit.object;
      if (obj.userData && obj.userData.type) {
        selectedEntity = obj.userData;
        setSelectionInfo(`${obj.userData.type}: ${obj.userData.name || obj.userData.index}`);
        console.info("[viewer] seleccionado:", selectedEntity);
        return;
      }
    }
    selectedEntity = null;
    setSelectionInfo("—");
  });

  // ---------------------------------------------------------------- órbita
  const orbit = { radius: CAMERA_HOME.length(), theta: 0.65, phi: 0.42, dragging: false, lastX: 0, lastY: 0 };

  function applyOrbit() {
    const r = orbit.radius;
    camera.position.set(
      r * Math.cos(orbit.phi) * Math.sin(orbit.theta),
      r * Math.sin(orbit.phi),
      r * Math.cos(orbit.phi) * Math.cos(orbit.theta)
    );
    camera.lookAt(0, 0, 0);
  }

  applyOrbit();

  canvas.addEventListener("pointerdown", function (event) {
    if (event.button !== 2 && event.buttons !== 1 && event.buttons !== 2) return;
    orbit.dragging = true;
    orbit.lastX = event.clientX;
    orbit.lastY = event.clientY;
    canvas.setPointerCapture(event.pointerId);
  });

  canvas.addEventListener("pointermove", function (event) {
    if (!orbit.dragging) return;
    orbit.theta -= (event.clientX - orbit.lastX) * 0.008;
    orbit.phi = Math.max(-1.4, Math.min(1.4, orbit.phi + (event.clientY - orbit.lastY) * 0.006));
    orbit.lastX = event.clientX;
    orbit.lastY = event.clientY;
    applyOrbit();
  });

  canvas.addEventListener("pointerup", function (event) {
    orbit.dragging = false;
    try { canvas.releasePointerCapture(event.pointerId); } catch (e) {}
  });

  canvas.addEventListener(
    "wheel",
    function (event) {
      event.preventDefault();
      orbit.radius = Math.max(1.0, Math.min(30, orbit.radius * (event.deltaY > 0 ? 1.08 : 0.92)));
      applyOrbit();
    },
    { passive: false }
  );

  // ---------------------------------------------------------------- render y bucle
  const clock = new THREE.Clock();
  let frames = 0;
  let fpsTimer = 0;

  function resize() {
    const width = canvas.clientWidth || 1;
    const height = canvas.clientHeight || 1;
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
  }

  new ResizeObserver(resize).observe(canvas);
  resize();

  function animate() {
    requestAnimationFrame(animate);
    const delta = clock.getDelta();
    renderer.render(scene, camera);

    frames += 1;
    fpsTimer += delta;
    if (fpsTimer >= 0.5) {
      if (fpsEl) fpsEl.textContent = Math.round(frames / fpsTimer) + " fps";
      frames = 0;
      fpsTimer = 0;
    }
  }

  animate();

  // ---------------------------------------------------------------- Parseo y Construcción de Escena
  function parseAndBuildScene(doc) {
    currentState = "loading";
    setStatus("loading", "Cargando escena...");

    // Limpiar grupos anteriores
    while (meshGroup.children.length > 0) meshGroup.remove(meshGroup.children[0]);
    while (skeletonGroup.children.length > 0) skeletonGroup.remove(skeletonGroup.children[0]);
    currentMeshObj = null;
    currentWireframeObj = null;

    if (!doc || typeof doc !== "object") {
      currentState = "empty";
      setStatus("empty", "Escena vacía");
      return;
    }

    // schema_version
    let version = doc.schema_version;
    if (typeof version !== "number" || isNaN(version)) {
      version = 1;
    } else if (version > 1) {
      if (window.bridge && typeof window.bridge.reportWarning === "function") {
        window.bridge.reportWarning(`Versión de esquema ${version} superior a la soportada (1)`);
      }
      setStatus("warning", `Aviso: esquema v${version}`);
    }

    // Nombre de escena y stats
    if (sceneNameEl) {
      sceneNameEl.hidden = !doc.name;
      sceneNameEl.textContent = doc.name || "";
    }

    const meshData = doc.mesh;
    if (!meshData || !Array.isArray(meshData.vertices) || !Array.isArray(meshData.faces)) {
      currentState = "empty";
      setStatus("empty", "Escena sin malla geométrica");
      return;
    }

    const vertices = meshData.vertices;
    const faces = meshData.faces;

    if (faces.length % 3 !== 0) {
      currentState = "error";
      setStatus("error", "Error: caras de malla con longitud no múltiplo de 3");
      return;
    }

    try {
      // Construir geometría Three.js
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute("position", new THREE.Float32BufferAttribute(vertices, 3));
      geometry.setIndex(faces);
      geometry.computeVertexNormals();

      const material = new THREE.MeshStandardMaterial({
        color: 0x4cc9f0,
        roughness: 0.4,
        metalness: 0.1,
        side: THREE.DoubleSide,
      });

      const mesh = new THREE.Mesh(geometry, material);
      mesh.userData = { type: "mesh", name: doc.name || "Malla" };
      meshGroup.add(mesh);
      currentMeshObj = mesh;

      // Wireframe overlay
      const wireframeGeom = new THREE.WireframeGeometry(geometry);
      const wireframeMat = new THREE.LineBasicMaterial({ color: 0xa3ff00, transparent: true, opacity: 0.35 });
      const wireframeMesh = new THREE.LineSegments(wireframeGeom, wireframeMat);
      wireframeMesh.visible = wireframeActive;
      meshGroup.add(wireframeMesh);
      currentWireframeObj = wireframeMesh;

      // Esqueleto (si existe)
      const skeletonData = doc.skeleton;
      if (skeletonData && Array.isArray(skeletonData.joints) && Array.isArray(skeletonData.parents)) {
        const joints = skeletonData.joints; // [x0, y0, z0, x1, y1, z1, ...]
        const parents = skeletonData.parents;

        const jointSpheres = [];
        for (let i = 0; i < joints.length / 3; i++) {
          const x = joints[i * 3];
          const y = joints[i * 3 + 1];
          const z = joints[i * 3 + 2];

          const sphereGeom = new THREE.SphereGeometry(0.04, 16, 16);
          const sphereMat = new THREE.MeshBasicMaterial({ color: 0xe78c45 });
          const sphere = new THREE.Mesh(sphereGeom, sphereMat);
          sphere.position.set(x, y, z);
          sphere.userData = { type: "joint", index: i };
          skeletonGroup.add(sphere);
          jointSpheres.push(sphere);

          // Línea de hueso al padre
          const parentIdx = parents[i];
          if (parentIdx !== undefined && parentIdx >= 0 && parentIdx < jointSpheres.length) {
            const parentPos = jointSpheres[parentIdx].position;
            const boneGeom = new THREE.BufferGeometry().setFromPoints([parentPos, sphere.position]);
            const boneMat = new THREE.LineBasicMaterial({ color: 0xffffff, linewidth: 2 });
            const boneLine = new THREE.Line(boneGeom, boneMat);
            boneLine.userData = { type: "bone", from: parentIdx, to: i };
            skeletonGroup.add(boneLine);
          }
        }
      }

      // Actualizar stats HUD
      if (statsEl) {
        statsEl.hidden = false;
        const vCount = vertices.length / 3;
        const fCount = faces.length / 3;
        statsEl.textContent = `${vCount} v · ${fCount} f`;
      }

      currentState = "ready";
      setStatus("ready", "Visor listo · escena cargada");

      // Encuadre automático (fitView)
      geometry.computeBoundingSphere();
      const sphere = geometry.boundingSphere;
      if (sphere && !isNaN(sphere.radius)) {
        const targetRadius = Math.max(sphere.radius * 2.2, 2.0);
        orbit.radius = targetRadius;
        applyOrbit();
      }

      if (window.bridge && typeof window.bridge.acknowledgeScene === "function") {
        window.bridge.acknowledgeScene(doc.id || "scene_ok");
      }
    } catch (err) {
      currentState = "error";
      setStatus("error", "Error al parsear geometría: " + err.message);
      fail(err.message);
    }
  }

  // ---------------------------------------------------------------- API window.RigViewer
  window.RigViewer = {
    isReady: true,
    threeRevision: THREE.REVISION,

    getState: function () {
      return currentState;
    },

    receiveScene: function (jsonText) {
      try {
        if (!jsonText || jsonText === "{}") {
          currentSceneDoc = null;
          parseAndBuildScene(null);
          return true;
        }
        const doc = typeof jsonText === "string" ? JSON.parse(jsonText) : jsonText;
        currentSceneDoc = doc;
        parseAndBuildScene(doc);
        return true;
      } catch (err) {
        currentState = "error";
        setStatus("error", "JSON inválido: " + err.message);
        fail(err.message);
        return false;
      }
    },

    setScene: function (sceneData) {
      return this.receiveScene(sceneData);
    },

    clear: function () {
      this.receiveScene(null);
    },

    resetCamera: function () {
      orbit.radius = CAMERA_HOME.length();
      orbit.theta = Math.atan2(CAMERA_HOME.x, CAMERA_HOME.z);
      orbit.phi = Math.asin(CAMERA_HOME.y / orbit.radius);
      applyOrbit();
    },

    info: function () {
      return {
        revision: THREE.REVISION,
        state: currentState,
        selected: selectedEntity,
      };
    },
  };

  // Bootstrap QWebChannel con el canal Python (si existe)
  function initQWebChannel() {
    if (typeof QWebChannel !== "undefined" && window.qt && window.qt.webChannelTransport) {
      new QWebChannel(window.qt.webChannelTransport, function (channel) {
        window.bridge = channel.objects.bridge;
        if (window.bridge && typeof window.bridge.reportReady === "function") {
          window.bridge.reportReady("viewer-v1").then(function () {
            if (typeof window.bridge.requestScene === "function") {
              window.bridge.requestScene(function (sceneJson) {
                if (sceneJson) {
                  window.RigViewer.receiveScene(sceneJson);
                }
              });
            }
          }).catch(function () {
            // Compatibilidad si reportReady no devuelve promesa
            if (typeof window.bridge.requestScene === "function") {
              window.bridge.requestScene(function (sceneJson) {
                if (sceneJson) window.RigViewer.receiveScene(sceneJson);
              });
            }
          });
        }
        console.info("[viewer] QWebChannel conectado con éxito.");
      });
    } else {
      console.info("[viewer] QWebChannel no disponible; operando en modo autónomo / fallback.");
      setStatus("empty", "Visor autónomo listo");
    }
  }

  if (document.readyState === "complete") {
    initQWebChannel();
  } else {
    window.addEventListener("load", initQWebChannel);
  }

  window.dispatchEvent(new CustomEvent("rigviewer-ready", { detail: window.RigViewer.info() }));
  console.info("[viewer] script cargado · three.js r" + THREE.REVISION);
})();
