// Photo crop (3:4) with pointer drag + keyboard arrows/zoom, and signature drawing with undo + clear.
(() => {
  const FRAME_W = 240, FRAME_H = 320;

  // ---- photo crop ----
  const fileInput = document.getElementById("photo-file");
  if (fileInput) {
    const box = document.getElementById("crop");
    const frame = document.getElementById("crop-frame");
    const img = document.getElementById("crop-img");
    const zoom = document.getElementById("crop-zoom");
    const px = document.getElementById("crop-x");
    const py = document.getElementById("crop-y");
    const out = { x: document.getElementById("cx"), y: document.getElementById("cy"), w: document.getElementById("cw"), h: document.getElementById("ch") };
    const hint = document.getElementById("crop-hint");
    let iw = 0, ih = 0;

    function clamp(val, min, max) {
      return Math.min(max, Math.max(min, val));
    }

    function update() {
      if (!iw) return;
      const cover = Math.max(FRAME_W / iw, FRAME_H / ih);
      const scale = cover * (Number(zoom.value) / 100);
      const vw = FRAME_W / scale, vh = FRAME_H / scale;
      // A direction with no spare picture left cannot move; say so instead of looking broken.
      const canX = iw - vw > 0.5, canY = ih - vh > 0.5;
      px.disabled = !canX;
      py.disabled = !canY;
      if (hint) {
        hint.textContent = !canX && !canY ? "Zoom in to move the picture."
          : !canY ? "This photo is wide, so it can only move left and right. Zoom in to move it up and down."
          : !canX ? "This photo is tall, so it can only move up and down. Zoom in to move it left and right."
          : "";
      }
      const x0 = canX ? (Number(px.value) / 100) * (iw - vw) : (iw - vw) / 2;
      const y0 = canY ? (Number(py.value) / 100) * (ih - vh) : (ih - vh) / 2;
      img.style.width = iw * scale + "px";
      img.style.height = ih * scale + "px";
      img.style.left = -x0 * scale + "px";
      img.style.top = -y0 * scale + "px";
      out.x.value = (x0 / iw).toFixed(5);
      out.y.value = (y0 / ih).toFixed(5);
      out.w.value = (vw / iw).toFixed(5);
      out.h.value = (vh / ih).toFixed(5);
    }

    fileInput.addEventListener("change", () => {
      const file = fileInput.files[0];
      if (!file) { box.hidden = true; return; }
      img.onload = () => {
        iw = img.naturalWidth; ih = img.naturalHeight;
        zoom.value = 100; px.value = 50; py.value = 50;
        box.hidden = false;
        update();
      };
      img.src = URL.createObjectURL(file);
    });
    [zoom, px, py].forEach((el) => el.addEventListener("input", update));

    let drag = null;
    frame.addEventListener("pointerdown", (e) => {
      drag = { x: e.clientX, y: e.clientY, px: Number(px.value), py: Number(py.value) };
      frame.setPointerCapture(e.pointerId);
    });
    frame.addEventListener("pointermove", (e) => {
      if (!drag || !iw) return;
      const cover = Math.max(FRAME_W / iw, FRAME_H / ih);
      const scale = cover * (Number(zoom.value) / 100);
      const spanX = (iw - FRAME_W / scale) * scale, spanY = (ih - FRAME_H / scale) * scale;
      if (spanX > 0) px.value = clamp(drag.px - ((e.clientX - drag.x) / spanX) * 100, 0, 100);
      if (spanY > 0) py.value = clamp(drag.py - ((e.clientY - drag.y) / spanY) * 100, 0, 100);
      update();
    });
    frame.addEventListener("pointerup", () => { drag = null; });

    // Keyboard accessibility (arrows to move, +/- to zoom)
    frame.addEventListener("keydown", (e) => {
      if (!iw) return;
      const step = e.shiftKey ? 10 : 4;
      if (e.key === "ArrowLeft") { px.value = clamp(Number(px.value) - step, 0, 100); e.preventDefault(); update(); }
      else if (e.key === "ArrowRight") { px.value = clamp(Number(px.value) + step, 0, 100); e.preventDefault(); update(); }
      else if (e.key === "ArrowUp") { py.value = clamp(Number(py.value) - step, 0, 100); e.preventDefault(); update(); }
      else if (e.key === "ArrowDown") { py.value = clamp(Number(py.value) + step, 0, 100); e.preventDefault(); update(); }
      else if (e.key === "+" || e.key === "=") { zoom.value = clamp(Number(zoom.value) + 10, 100, 300); e.preventDefault(); update(); }
      else if (e.key === "-" || e.key === "_") { zoom.value = clamp(Number(zoom.value) - 10, 100, 300); e.preventDefault(); update(); }
    });
  }

  // ---- signature pad with undo & clear ----
  const pad = document.getElementById("sig-pad");
  if (pad) {
    const ctx = pad.getContext("2d");
    ctx.lineWidth = 3; ctx.lineCap = "round"; ctx.lineJoin = "round"; ctx.strokeStyle = "#14146e";
    let drawing = false, inked = false;
    const history = [];
    const pos = (e) => {
      const r = pad.getBoundingClientRect();
      return [(e.clientX - r.left) * (pad.width / r.width), (e.clientY - r.top) * (pad.height / r.height)];
    };
    pad.addEventListener("pointerdown", (e) => {
      history.push(ctx.getImageData(0, 0, pad.width, pad.height));
      if (history.length > 25) history.shift();
      drawing = true;
      pad.setPointerCapture(e.pointerId);
      ctx.beginPath();
      ctx.moveTo(...pos(e));
    });
    pad.addEventListener("pointermove", (e) => {
      if (!drawing) return;
      ctx.lineTo(...pos(e));
      ctx.stroke();
      inked = true;
    });
    pad.addEventListener("pointerup", () => { drawing = false; });

    const undoBtn = document.getElementById("sig-undo");
    if (undoBtn) {
      undoBtn.addEventListener("click", () => {
        const prev = history.pop();
        if (prev) {
          ctx.putImageData(prev, 0, 0);
          inked = history.length > 0;
        } else {
          ctx.clearRect(0, 0, pad.width, pad.height);
          inked = false;
        }
      });
    }
    document.getElementById("sig-clear").addEventListener("click", () => {
      history.length = 0;
      ctx.clearRect(0, 0, pad.width, pad.height);
      inked = false;
    });
    document.getElementById("sig-draw-form").addEventListener("submit", (e) => {
      if (!inked) { e.preventDefault(); e.stopImmediatePropagation(); window.alert("Draw your signature first."); return; }
      document.getElementById("sig-drawn").value = pad.toDataURL("image/png");
    });
  }
})();
