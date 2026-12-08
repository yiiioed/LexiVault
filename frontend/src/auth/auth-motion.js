/* Progressive enhancement for the authentication artwork. No form state is touched. */
(function () {
  'use strict';
  const panel = document.querySelector('.auth-page .brand-panel');
  const scene = panel && panel.querySelector('.brand-art');
  const wrapper = panel && panel.querySelector('.brand-art-motion');
  const canvas = document.getElementById('brand-live-canvas');
  if (!panel || !scene || !wrapper || !canvas) return;

  const root = document.documentElement;
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
  const fine = window.matchMedia('(pointer: fine)');
  const compact = window.matchMedia('(max-width: 700px)');
  const pointer = {
    x: 0, y: 0, targetX: 0, targetY: 0,
    focusX: 0.56, focusY: 0.55, targetFocusX: 0.56, targetFocusY: 0.55,
    hover: 0, targetHover: 0
  };
  const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
  let visible = true;
  let pageHidden = false;
  let disposed = false;
  let engine = null;
  let gpuAttempted = false;
  let frame = 0;
  let lastTick = 0;
  let lastDraw = 0;
  let time = 0;
  let theme = root.dataset.theme === 'dark' ? 1 : 0;
  let targetTheme = theme;

  function active() {
    return !disposed && !reduced.matches && visible && !document.hidden && !pageHidden;
  }
  function stop() {
    if (frame) window.cancelAnimationFrame(frame);
    frame = 0;
    lastTick = lastDraw = 0;
  }
  function wake() {
    if (active() && !frame) frame = window.requestAnimationFrame(tick);
  }
  function draw() {
    if (!engine || !engine.ready || reduced.matches || disposed) return;
    try {
      engine.draw(time, theme, pointer);
      scene.dataset.renderer = 'webgl';
    } catch (_) {
      engine.destroy();
      engine = null;
      delete scene.dataset.renderer;
    }
  }
  function tick(timestamp) {
    frame = 0;
    if (!active()) return;
    const dt = lastTick ? clamp((timestamp - lastTick) / 1000, 0, 0.05) : 0;
    lastTick = timestamp;
    time += dt;
    const easing = 1 - Math.exp(-dt * 5.5);
    pointer.x += (pointer.targetX - pointer.x) * easing;
    pointer.y += (pointer.targetY - pointer.y) * easing;
    pointer.focusX += (pointer.targetFocusX - pointer.focusX) * easing;
    pointer.focusY += (pointer.targetFocusY - pointer.focusY) * easing;
    pointer.hover += (pointer.targetHover - pointer.hover) * (1 - Math.exp(-dt * 4.5));
    theme += (targetTheme - theme) * (1 - Math.exp(-dt * 5));
    const pointerMoving = Math.abs(pointer.x - pointer.targetX) + Math.abs(pointer.y - pointer.targetY)
      + Math.abs(pointer.hover - pointer.targetHover)
      + Math.abs(pointer.focusX - pointer.targetFocusX) + Math.abs(pointer.focusY - pointer.targetFocusY) > 0.001;
    const themeMoving = Math.abs(theme - targetTheme) > 0.001;
    if (!pointerMoving) {
      pointer.x = pointer.targetX; pointer.y = pointer.targetY;
      pointer.focusX = pointer.targetFocusX; pointer.focusY = pointer.targetFocusY;
      pointer.hover = pointer.targetHover;
    }
    if (!themeMoving) theme = targetTheme;
    const interval = compact.matches ? 1000 / 24 : 1000 / 30;
    if (!lastDraw || timestamp - lastDraw >= interval - 0.5) {
      wrapper.style.setProperty('--motion-x', pointer.x.toFixed(4));
      wrapper.style.setProperty('--motion-y', pointer.y.toFixed(4));
      panel.style.setProperty('--reveal-x', ((pointer.x + 1) * 50).toFixed(2) + '%');
      panel.style.setProperty('--reveal-y', ((pointer.y + 1) * 50).toFixed(2) + '%');
      panel.style.setProperty('--reveal-strength', pointer.hover.toFixed(4));
      draw();
      lastDraw = timestamp;
    }
    // CSS owns the fallback's ambient movement; an idle fallback needs no JS loop.
    if ((engine && engine.ready) || pointerMoving || themeMoving) wake();
    else lastTick = lastDraw = 0;
  }
  function sync() {
    if (disposed) return;
    document.body.dataset.motionState = reduced.matches ? 'reduced' : active() ? 'running' : 'suspended';
    if (reduced.matches) {
      stop();
      delete scene.dataset.renderer;
      pointer.x = pointer.y = pointer.targetX = pointer.targetY = 0;
      pointer.hover = pointer.targetHover = 0;
      panel.style.setProperty('--reveal-strength', '0');
      wrapper.style.removeProperty('--motion-x');
      wrapper.style.removeProperty('--motion-y');
      if (engine) { engine.destroy(); engine = null; }
      gpuAttempted = false;
      return;
    }
    if (!gpuAttempted && active()) {
      gpuAttempted = true;
      engine = createRenderer();
    }
    if (active()) wake();
    else {
      stop();
      theme = targetTheme;
      if (!document.hidden && visible && !pageHidden) draw();
    }
  }
  function move(event) {
    if (!active() || !fine.matches || (event.pointerType && !['mouse', 'pen'].includes(event.pointerType))) return;
    const bounds = panel.getBoundingClientRect();
    if (!bounds.width || !bounds.height) return;
    pointer.targetX = clamp((event.clientX - bounds.left) / bounds.width * 2 - 1, -1, 1);
    pointer.targetY = clamp((event.clientY - bounds.top) / bounds.height * 2 - 1, -1, 1);
    const artwork = scene.getBoundingClientRect();
    if (artwork.width && artwork.height) {
      pointer.targetFocusX = clamp((event.clientX - artwork.left) / artwork.width, -2, 3);
      pointer.targetFocusY = clamp((event.clientY - artwork.top) / artwork.height, -2, 3);
    }
    pointer.targetHover = 1;
    wake();
  }
  function leave() { pointer.targetX = pointer.targetY = 0; pointer.targetHover = 0; wake(); }
  function resize() {
    if (engine) engine.invalidateSize();
    if (active()) wake();
    else if (!document.hidden && !pageHidden) draw();
  }
  function mediaChange() { if (!fine.matches) leave(); sync(); resize(); }
  function listenMedia(query) {
    if (query.addEventListener) query.addEventListener('change', mediaChange);
    else query.addListener(mediaChange);
  }
  function unlistenMedia(query) {
    if (query.removeEventListener) query.removeEventListener('change', mediaChange);
    else query.removeListener(mediaChange);
  }

  function createRenderer() {
    const sources = window.LexiVaultMotionShaders;
    if (!sources) return null;
    let gl;
    try {
      gl = canvas.getContext('webgl', {
        // CSS feathers the canvas and the still image against the same backdrop.
        alpha: false, antialias: false,
        depth: false, stencil: false, preserveDrawingBuffer: false, powerPreference: 'low-power'
      });
    } catch (_) { return null; }
    if (!gl) return null;
    const shaders = [];
    const textures = [];
    const images = [];
    let program;
    let buffer;
    let alive = true;
    let sizePending = true;
    const renderer = {ready: false, draw: render, invalidateSize() { sizePending = true; }, destroy};
    function destroy() {
      alive = false;
      renderer.ready = false;
      images.forEach(img => { img.onload = img.onerror = null; });
      textures.forEach(texture => gl.deleteTexture(texture));
      shaders.forEach(shader => gl.deleteShader(shader));
      if (buffer) gl.deleteBuffer(buffer);
      if (program) gl.deleteProgram(program);
    }
    function compile(type, source) {
      const shader = gl.createShader(type);
      if (!shader) throw new Error('Shader unavailable');
      shaders.push(shader);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error('Shader compilation failed');
      return shader;
    }
    let uniforms;
    function size() {
      if (!alive) return;
      const rect = scene.getBoundingClientRect();
      const width = Math.max(1, rect.width);
      const height = Math.max(1, rect.height);
      const ratio = Math.min(window.devicePixelRatio || 1, compact.matches ? 1 : 1.5,
        Math.sqrt((compact.matches ? 360000 : 1000000) / (width * height)));
      const w = Math.max(1, Math.round(width * ratio));
      const h = Math.max(1, Math.round(height * ratio));
      if (canvas.width !== w) canvas.width = w;
      if (canvas.height !== h) canvas.height = h;
    }
    function render(elapsed, mode, point) {
      if (!alive || !renderer.ready) return;
      // Changing the backing size clears the canvas. Resize only in a frame we paint.
      if (sizePending) {
        size();
        sizePending = false;
      }
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.useProgram(program);
      gl.uniform1f(uniforms.time, elapsed);
      gl.uniform1f(uniforms.theme, mode);
      gl.uniform2f(uniforms.pointer, point.x, point.y);
      gl.uniform2f(uniforms.focus, point.focusX, point.focusY);
      gl.uniform1f(uniforms.hover, point.hover);
      gl.uniform2f(uniforms.resolution, canvas.width, canvas.height);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    }
    try {
      const vertex = compile(gl.VERTEX_SHADER, sources.vertex);
      const fragment = compile(gl.FRAGMENT_SHADER, sources.fragment);
      program = gl.createProgram();
      gl.attachShader(program, vertex); gl.attachShader(program, fragment); gl.linkProgram(program);
      if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error('Shader linking failed');
      gl.useProgram(program);
      buffer = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
      const position = gl.getAttribLocation(program, 'a_position');
      gl.enableVertexAttribArray(position); gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);
      uniforms = Object.fromEntries(['time', 'theme', 'pointer', 'focus', 'hover', 'resolution'].map(name => [name, gl.getUniformLocation(program, 'u_' + name)]));
      let loaded = 0;
      ['.art-crop--day img', '.art-crop--night img'].forEach((selector, index) => {
        const image = new window.Image();
        images.push(image);
        image.onload = function () {
          if (!alive || disposed) return;
          try {
            const texture = gl.createTexture();
            textures.push(texture);
            gl.activeTexture(gl.TEXTURE0 + index); gl.bindTexture(gl.TEXTURE_2D, texture);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
            gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
            gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
            gl.useProgram(program);
            gl.uniform1i(gl.getUniformLocation(program, index ? 'u_night' : 'u_day'), index);
            loaded++;
            if (loaded === 2) {
              renderer.ready = true;
              theme = targetTheme;
              if (!reduced.matches && !document.hidden && visible && !pageHidden) draw();
              wake();
            }
          } catch (_) { failed(); }
        };
        image.onerror = failed;
        image.src = panel.querySelector(selector).src;
      });
      return renderer;
    } catch (_) { destroy(); return null; }
    function failed() {
      destroy();
      if (engine === renderer) engine = null;
      delete scene.dataset.renderer;
    }
  }

  panel.addEventListener('pointermove', move, {passive: true});
  panel.addEventListener('pointerleave', leave, {passive: true});
  document.addEventListener('visibilitychange', sync);
  window.addEventListener('resize', resize, {passive: true});
  [reduced, fine, compact].forEach(listenMedia);
  const attributes = new window.MutationObserver(function () {
    targetTheme = root.dataset.theme === 'dark' ? 1 : 0;
    sync();
  });
  attributes.observe(root, {attributes: true, attributeFilter: ['data-theme']});
  let intersection;
  if (window.IntersectionObserver) {
    intersection = new window.IntersectionObserver(entries => {
      visible = entries.some(entry => entry.isIntersecting);
      sync();
    }, {threshold: 0});
    intersection.observe(panel);
  }
  let dimensions;
  if (window.ResizeObserver) {
    dimensions = new window.ResizeObserver(resize);
    dimensions.observe(scene);
  }
  canvas.addEventListener('webglcontextlost', function (event) {
    event.preventDefault();
    if (engine) { engine.destroy(); engine = null; }
    delete scene.dataset.renderer;
    sync();
  });
  canvas.addEventListener('webglcontextrestored', function () {
    gpuAttempted = false;
    sync();
  });
  window.addEventListener('pagehide', function (event) {
    pageHidden = true;
    sync();
    if (event.persisted) return;
    disposed = true;
    if (engine) { engine.destroy(); engine = null; }
    attributes.disconnect();
    if (intersection) intersection.disconnect();
    if (dimensions) dimensions.disconnect();
    [reduced, fine, compact].forEach(unlistenMedia);
    panel.removeEventListener('pointermove', move);
    panel.removeEventListener('pointerleave', leave);
    document.removeEventListener('visibilitychange', sync);
    window.removeEventListener('resize', resize);
  });
  window.addEventListener('pageshow', function () { pageHidden = false; sync(); });
  sync();
})();
