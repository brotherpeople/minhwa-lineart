// 변환 서버 호출: 민화 원본 → 선의 진하기(0~1, 클수록 선)
(function (LD) {
  'use strict';

  // 변환 서버(server/klein_server.py)에 그림을 보내고 선화 PNG 를 받아 진하기(0~1)로 바꾼다
  let klein = null;  // null = 아직 모름, true/false
  async function hasKlein() {
    if (klein !== null) return klein;
    klein = false;
    if (location.protocol.startsWith('http')) {
      try { klein = (await (await fetch('/api/health')).json()).ok === true; } catch (e) { klein = false; }
    }
    return klein;
  }

  async function kleinConvert(rgba, w, h, seed, model) {
    const c = document.createElement('canvas'); c.width = w; c.height = h;
    const ctx = c.getContext('2d');
    ctx.putImageData(new ImageData(new Uint8ClampedArray(rgba), w, h), 0, 0);
    const blob = await new Promise((r) => c.toBlob(r, 'image/png'));
    // 변환은 몇 분 걸려서, 작업만 맡기고 끝났는지 1초마다 묻는다 (오래 붙잡은 요청은 Mac 창이 끊음)
    const start = await fetch('/api/convert?seed=' + (seed || 42) + '&model=' + (model || 'klein4b'), { method: 'POST', body: blob });
    const sj = await start.json().catch(() => ({}));
    if (!start.ok || !sj.job) throw new Error('변환 실패: ' + (sj.error || start.status));
    let res;
    for (;;) {
      await new Promise((r) => setTimeout(r, 1000));
      res = await fetch('/api/convert/result?job=' + sj.job);
      if (res.status !== 202) break;
    }
    if (!res.ok) throw new Error('변환 실패: ' + ((await res.json().catch(() => ({}))).error || res.status));
    const img = await createImageBitmap(await res.blob());
    ctx.clearRect(0, 0, w, h); ctx.drawImage(img, 0, 0, w, h);
    const d = ctx.getImageData(0, 0, w, h).data, out = new Float32Array(w * h);
    for (let i = 0; i < w * h; i++) out[i] = 1 - d[i * 4] / 255;
    return out;
  }

  async function convert(rgba, w, h, seed, model) {
    if (!(await hasKlein())) throw new Error('변환 서버에 연결하지 못했습니다. 프로그램을 다시 열어 주세요.');
    return kleinConvert(rgba, w, h, seed, model);
  }

  Object.assign(LD, { convert, hasKlein });
})(window.LD = window.LD || {});
