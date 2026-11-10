// Photo crop (3:4) and signature drawing. Runs only on the photo and signature page.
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
    let iw = 0, ih = 0;

    function update() {
      if (!iw) return;
      const cover = Math.max(FRAME_W / iw, FRAME_H / ih);
      const scale = cover * (Number(zoom.value) / 100);
      const vw = FRAME_W / scale, vh = FRAME_H / scale;
      const x0 = (Number(px.value) / 100) * (iw - vw);
      const y0 = (Number(py.value) / 100) * (ih - vh);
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
    frame.addEventListener("pointerdown", (e) => { drag = { x: e.clientX, y: e.clientY, px: Number(px.value), py: Number(py.value) }; frame.setPointerCapture(e.pointerId); });
    frame.addEventListener("pointermove", (e) => {
      if (!drag || !iw) return;
      const cover = Math.max(FRAME_W / iw, FRAME_H / ih);
      const scale = cover * (Number(zoom.value) / 100);
      const spanX = (iw - FRAME_W / scale) * scale, spanY = (ih - FRAME_H / scale) * scale;
      if (spanX > 0) px.value = Math.min(100, Math.max(0, drag.px - ((e.clientX - drag.x) / spanX) * 100));
      if (spanY > 0) py.value = Math.min(100, Math.max(0, drag.py - ((e.clientY - drag.y) / spanY) * 100));
      update();
    });
    frame.addEventListener("pointerup", () => { drag = null; });
  }

  // ---- signature pad ----
  const pad = document.getElementById("sig-pad");
  if (pad) {
    const ctx = pad.getContext("2d");
    ctx.lineWidth = 3; ctx.lineCap = "round"; ctx.lineJoin = "round"; ctx.strokeStyle = "#14146e";
    let drawing = false, inked = false;
    const pos = (e) => {
      const r = pad.getBoundingClientRect();
      return [(e.clientX - r.left) * (pad.width / r.width), (e.clientY - r.top) * (pad.height / r.height)];
    };
    pad.addEventListener("pointerdown", (e) => { drawing = true; pad.setPointerCapture(e.pointerId); ctx.beginPath(); ctx.moveTo(...pos(e)); });
    pad.addEventListener("pointermove", (e) => { if (!drawing) return; ctx.lineTo(...pos(e)); ctx.stroke(); inked = true; });
    pad.addEventListener("pointerup", () => { drawing = false; });
    document.getElementById("sig-clear").addEventListener("click", () => { ctx.clearRect(0, 0, pad.width, pad.height); inked = false; });
    document.getElementById("sig-draw-form").addEventListener("submit", (e) => {
      if (!inked) { e.preventDefault(); e.stopImmediatePropagation(); window.alert("Draw your signature first."); return; }
      document.getElementById("sig-drawn").value = pad.toDataURL("image/png");
    });
  }
})();
