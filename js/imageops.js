// 기본 이미지 연산. 모든 흑백 이미지는 Float32Array(값 0..1, 가로 w, 세로 h)로 다룬다.
(function (LD) {
  'use strict';

  function clampi(v, lo, hi) { return v < lo ? lo : v > hi ? hi : v; }

  // 가우시안 커널로 가로·세로 분리 블러. 경계는 가장자리 픽셀을 반복한다.
  function blurSeparable(src, w, h, kernel) {
    const r = (kernel.length - 1) >> 1;
    const tmp = new Float32Array(w * h), out = new Float32Array(w * h);
    for (let y = 0; y < h; y++) {
      const row = y * w;
      for (let x = 0; x < w; x++) {
        let s = 0;
        for (let k = -r; k <= r; k++) s += kernel[k + r] * src[row + clampi(x + k, 0, w - 1)];
        tmp[row + x] = s;
      }
    }
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        let s = 0;
        for (let k = -r; k <= r; k++) s += kernel[k + r] * tmp[clampi(y + k, 0, h - 1) * w + x];
        out[y * w + x] = s;
      }
    }
    return out;
  }

  function gaussKernel(sigma) {
    const r = Math.max(1, Math.ceil(3 * sigma));
    const k = new Float32Array(2 * r + 1);
    let sum = 0;
    for (let i = -r; i <= r; i++) { k[i + r] = Math.exp(-(i * i) / (2 * sigma * sigma)); sum += k[i + r]; }
    for (let i = 0; i < k.length; i++) k[i] /= sum;
    return k;
  }

  // 적분 영상 기반 박스 평균 (반경 r). 큰 블러에 쓴다.
  function boxMean(src, w, h, r) {
    const W = w + 1;
    const I = new Float64Array(W * (h + 1));
    for (let y = 0; y < h; y++) {
      let rs = 0;
      for (let x = 0; x < w; x++) {
        rs += src[y * w + x];
        I[(y + 1) * W + x + 1] = I[y * W + x + 1] + rs;
      }
    }
    const out = new Float32Array(w * h);
    for (let y = 0; y < h; y++) {
      const y0 = Math.max(0, y - r), y1 = Math.min(h, y + r + 1);
      for (let x = 0; x < w; x++) {
        const x0 = Math.max(0, x - r), x1 = Math.min(w, x + r + 1);
        const s = I[y1 * W + x1] - I[y0 * W + x1] - I[y1 * W + x0] + I[y0 * W + x0];
        out[y * w + x] = s / ((y1 - y0) * (x1 - x0));
      }
    }
    return out;
  }

  function gaussianBlur(src, w, h, sigma) {
    if (sigma <= 0) return Float32Array.from(src);
    if (sigma <= 6) return blurSeparable(src, w, h, gaussKernel(sigma));
    // 큰 시그마는 박스 블러 3회로 근사
    const r = Math.max(1, Math.round((Math.sqrt(4 * sigma * sigma + 1) - 1) / 2));
    return boxMean(boxMean(boxMean(src, w, h, r), w, h, r), w, h, r);
  }

  Object.assign(LD, { gaussianBlur, boxMean });
})(window.LD = window.LD || {});
