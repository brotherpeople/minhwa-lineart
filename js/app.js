// UI: 이미지 불러오기 → 변환(캐시) → 진하기 정리 → 보정 → 저장
(function (LD) {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const stage = $('stage'), srcCv = $('src'), outCv = $('out'), underCv = $('under');
  // 픽셀을 자주 읽는 캔버스는 처음 컨텍스트를 만들 때 알려 줘야 빠르다.
  srcCv.getContext('2d', { willReadFrequently: true });
  outCv.getContext('2d', { willReadFrequently: true });

  // 작업 해상도: 긴 변 1200px 기준. 세로로 긴 족자처럼 짧은 변이 600px보다 작아지면
  // 짧은 변을 600px로 맞춘다 (긴 변 최대 2400px).
  const WORK_SIZE = 1200, MIN_SHORT = 600, MAX_LONG = 2400;
  // klein 은 약 1MP 로 그린 뒤 키워 선을 다시 세운다. 화면에서는 긴 변 PREVIEW 로 보여 주고,
  // 저장할 때 프로그램(파이썬)이 "크기" 단계의 긴 변으로 다시 그린다 (300dpi 인쇄 기준 종이 크기)
  const PREVIEW = 3600;
  const SIZES = [{ name: '고화질', long: 7000, paper: 'A2', cm: '42×59cm' },
    { name: '초고화질', long: 10000, paper: 'A1', cm: '59×84cm' }, { name: '최고화질', long: 14000, paper: 'A0', cm: '84×119cm' }];

  // 선은 "진하기 등고선"으로 다시 그린다: 키운 진하기를 살짝 흐린 뒤, 진하기 = 기준값인 곳을 선의 테두리로 보고
  // 테두리까지의 거리(px)로 1px 폭의 부드러운 가장자리를 만든다 (계단 없이 매끈한 곡선).
  // "선" 단계(1~10) 하나가 기준값을 정한다: 1 = 0.72(진한 선만, 가늘게) … 10 = 0.27(옅은 잔선까지, 굵게)
  const levelOf = (k) => 0.72 - (k - 1) * 0.05;

  const state = {
    seed: 42, model: null, models: [], cache: {}, promptVer: 0,
    img: null, w: 0, h: 0, rgba: null,
    line: null, busy: false, pending: false,
  };

  if (window.ort) {
    ort.env.wasm.wasmPaths = 'https://cdn.jsdelivr.net/npm/onnxruntime-web@1.22.0/dist/';
    ort.env.wasm.numThreads = self.crossOriginIsolated ? Math.min(4, navigator.hardwareConcurrency || 1) : 1;
  }

  // ---------- 컨트롤
  const num = (id) => parseFloat($(id).value);
  function syncOutputs() {
    document.querySelectorAll('output[data-for]').forEach((o) => { o.textContent = $(o.dataset.for).value; });
    underCv.style.opacity = $('overlay').checked ? 0.35 : 0;
  }
  function segmented(id, onPick) {
    $(id).addEventListener('click', (e) => {
      const b = e.target.closest('button');
      if (!b) return;
      $(id).querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
      onPick(b.dataset.v);
    });
  }
  document.querySelectorAll('.panel input').forEach((el) => el.addEventListener('input', syncOutputs));
  $('level').addEventListener('input', () => { if (state.line && !state.busy) draw(); });
  $('regen').addEventListener('click', () => {
    if (!state.rgba || state.busy) return;
    state.seed += 1; state.line = null; run();
  });

  // ---------- 이미지 불러오기
  function openFile(file) {
    if (!file || !file.type.startsWith('image/')) return;
    const img = new Image();
    img.onload = () => {
      state.img = img;
      state.name = (file.name || 'lineart').replace(/\.[^.]+$/, '') + '_lineart';
      Object.assign(state, { seed: 42, cache: {} });
      loadWorking();
      $('drop').hidden = true;
      document.querySelectorAll('.view').forEach((v) => { v.hidden = false; });
      run();
    };
    img.src = URL.createObjectURL(file);
  }

  // 작업 해상도에 맞춰 리샘플 (작은 이미지는 확대)
  function loadWorking() {
    const long = Math.max(state.img.naturalWidth, state.img.naturalHeight);
    const short = Math.min(state.img.naturalWidth, state.img.naturalHeight);
    const s = state.klein ? PREVIEW / long
      : Math.min(MAX_LONG / long, Math.max(WORK_SIZE / long, MIN_SHORT / short));
    const w = Math.max(1, Math.round(state.img.naturalWidth * s));
    const h = Math.max(1, Math.round(state.img.naturalHeight * s));
    for (const c of [srcCv, outCv, underCv]) { c.width = w; c.height = h; }
    const ctx = srcCv.getContext('2d');
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(state.img, 0, 0, w, h);
    underCv.getContext('2d').drawImage(srcCv, 0, 0);
    Object.assign(state, { w, h, rgba: ctx.getImageData(0, 0, w, h).data, line: null });
  }

  // "크기"는 저장할 때만 쓴다 (화면은 그대로)
  function syncSize() {
    const z = SIZES[num('size')];
    $('sizeOut').textContent = `${z.name} · ${z.paper}`;
    $('sizeHint').textContent = `${z.paper}(${z.cm}) 크기로 크게 인쇄해도 깨끗합니다. 클수록 저장이 오래 걸립니다.`;
  }
  $('size').addEventListener('input', syncSize);
  syncSize();

  // 모델 결과(약 1MP 그림)를 작업 크기로 키워 진하기(0~1, 클수록 선)로 바꾼다
  async function toLine(blob) {
    const { w, h } = state, bmp = await createImageBitmap(blob);
    state.srcW = bmp.width;
    const c = document.createElement('canvas'); c.width = w; c.height = h;
    const ctx = c.getContext('2d', { willReadFrequently: true });
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(bmp, 0, 0, w, h);
    const d = ctx.getImageData(0, 0, w, h).data, out = new Float32Array(w * h);
    for (let i = 0; i < w * h; i++) out[i] = 1 - d[i * 4] / 255;
    return out;
  }

  $('file').addEventListener('change', (e) => openFile(e.target.files[0]));
  stage.addEventListener('dragover', (e) => { e.preventDefault(); stage.classList.add('dragging'); });
  stage.addEventListener('dragleave', () => stage.classList.remove('dragging'));
  stage.addEventListener('drop', (e) => {
    e.preventDefault(); stage.classList.remove('dragging');
    openFile(e.dataTransfer.files[0]);
  });
  window.addEventListener('paste', (e) => {
    const item = [...(e.clipboardData?.items || [])].find((i) => i.type.startsWith('image/'));
    if (item) openFile(item.getAsFile());
  });

  // ---------- 변환 (모델은 이미지마다 한 번만 돌리고, 디테일·굵기는 그 결과로 다시 그린다)
  const nextFrame = () => new Promise((r) => setTimeout(r, 30));

  async function run() {
    if (!state.rgba) return;
    if (state.busy) { state.pending = true; return; }
    state.busy = true;
    const t0 = performance.now();
    try {
      if (!state.line && state.klein && !state.model) { setStatus('먼저 왼쪽 "모델"에서 모델을 내려받거나 골라 주세요.'); return; }
      if (!state.line) {
        setStatus(`${modelInfo().name} 변환 중… (${modelInfo().time}, 모델을 처음 읽을 때는 더 걸립니다)`); await nextFrame();
        const key = `${state.model}:${state.seed}:${state.promptVer}`;
        if (!state.cache[key] && state.klein) startProgress();
        try {
          state.cache[key] = state.cache[key] || await LD.convert(state.rgba, state.w, state.h, state.seed, state.model);
        } finally { stopProgress(); }
        state.line = await toLine(state.cache[key]);
        state.result = state.cache[key];
      }
      draw();
      $('save').disabled = false;
      const kl = await LD.hasKlein();
      $('regen').disabled = !kl;
      setStatus(`${(performance.now() - t0) / 1000 | 0}초` + (kl ? ` · ${modelInfo().name} · 버전 ${state.seed - 41}` : ''));
    } catch (err) {
      console.error(err);
      setStatus('오류: ' + err.message);
    } finally {
      state.busy = false;
      if (state.pending) { state.pending = false; run(); }
    }
  }

  // 그림마다 진하기를 상위 0.5% 기준으로 맞춘다 (0~1)
  function normalized(s) {
    // 큰 그림에서도 빠르게: 정렬 대신 4096칸 히스토그램으로 상위 0.5% 값을 찾는다 (진하기는 1/255 단위라 같은 값)
    const N = 4096, hist = new Uint32Array(N + 1);
    for (let i = 0; i < s.length; i++) hist[Math.min(N, Math.max(0, Math.round(s[i] * N)))]++;
    let k = 0, c = 0;
    const want = Math.floor(s.length * 0.995);
    while (k < N && c + hist[k] <= want) c += hist[k++];
    const top = Math.max(1e-3, k / N);
    return s.map((x) => Math.min(1, x / top));
  }

  // 그림마다 한 번: 정규화 → 살짝 흐림 → 기울기 크기. 슬라이더는 기준값만 바꿔 다시 칠한다.
  function prepare() {
    const { w, h } = state;
    const n = normalized(state.line);
    // 받은 그림(모델이 그린 것을 4배 확대) 대비 화면 배율. 저장(app.py)과 같은 흐림이 되게 한다
    const scale = state.klein ? Math.max(1, w / state.srcW) : 1;
    const b = LD.gaussianBlur(n, w, h, 0.4 * scale);
    const g = new Float32Array(w * h);
    for (let y = 0; y < h; y++) {
      const ym = y > 0 ? y - 1 : y, yp = y < h - 1 ? y + 1 : y;
      for (let x = 0; x < w; x++) {
        const xm = x > 0 ? x - 1 : x, xp = x < w - 1 ? x + 1 : x;
        const gx = (b[y * w + xp] - b[y * w + xm]) / 2, gy = (b[yp * w + x] - b[ym * w + x]) / 2;
        g[y * w + x] = Math.sqrt(gx * gx + gy * gy) + 1e-4;
      }
    }
    state.prep = { b, g, of: state.line };
  }

  function draw() {
    if (!state.prep || state.prep.of !== state.line) prepare();
    const { b, g } = state.prep, { w, h } = state;
    const L = levelOf(num('level'));
    const ctx = outCv.getContext('2d');
    const img = ctx.createImageData(w, h), d = img.data;
    for (let i = 0, j = 0; i < b.length; i++, j += 4) {
      const ink = Math.min(1, Math.max(0, 0.5 + (b[i] - L) / g[i]));
      d[j] = d[j + 1] = d[j + 2] = Math.round(255 * (1 - ink)); d[j + 3] = 255;
    }
    ctx.putImageData(img, 0, 0);
  }

  function setStatus(t) { $('status').textContent = t; }

  // ---------- 저장 (PNG)
  function download(blob, name) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  const baseName = () => (state.name || 'lineart') + (state.seed > 42 ? `_v${state.seed - 41}` : '');
  const blobToDataURL = (b) => new Promise((r) => { const f = new FileReader(); f.onload = () => r(f.result); f.readAsDataURL(b); });
  $('save').addEventListener('click', async () => {
    if (window.pywebview?.api?.save_big && state.result) {  // 데스크탑 프로그램: 고른 크기로 다시 그려 저장
      const z = SIZES[num('size')], s = z.long / Math.max(state.w, state.h);
      const w = Math.round(state.w * s), h = Math.round(state.h * s);
      const btn = $('save'), prev = $('status').textContent;
      btn.disabled = true; setStatus(`${w.toLocaleString()}×${h.toLocaleString()}px 로 저장 중… (크면 1분 넘게 걸릴 수 있습니다)`);
      try {
        const path = await window.pywebview.api.save_big(await blobToDataURL(state.result), baseName() + '.png', w, h, levelOf(num('level')));
        setStatus(path ? '저장: ' + path : prev);
      } catch (e) { setStatus('저장 실패: ' + (e.message || e)); }
      finally { btn.disabled = false; }
      return;
    }
    if (window.pywebview?.api?.save_png) {  // 데스크탑 프로그램: 운영체제 저장 창
      const path = await window.pywebview.api.save_png(outCv.toDataURL('image/png'), baseName() + '.png');
      if (path) setStatus('저장: ' + path);
      return;
    }
    outCv.toBlob((b) => download(b, baseName() + '.png'), 'image/png');
  });

  syncOutputs();
  // ---------- 진행 막대: 서버의 진행 신호(/api/progress)를 0.5초마다 읽는다
  //   엔진 켜기 0~10% → 모델 읽기 10~35% (시간으로 천천히) → 그리기 단계 k/4 로 35~90% → 마무리 92%
  let progTimer = null;
  const ease = (t, tau) => 1 - Math.exp(-t / tau);  // 끝을 모를 때 천천히 다가가는 곡선
  function startProgress() {
    $('prog').hidden = false; $('progBar').style.width = '0%'; showProgress(0, '준비 중…');
    progTimer = setInterval(async () => {
      try {
        const p = await (await fetch('/api/progress')).json();
        if (!p.active) return;
        const t = p.elapsed, sec = ` (${Math.round(t)}초)`;
        if (p.stage === 'start') showProgress(10 * ease(t, 15), '변환 엔진 켜는 중…' + sec);
        else if (p.stage === 'prepare') showProgress(10 + 25 * ease(t, 20), '모델 읽는 중…' + sec);
        else if (p.stage === 'sample' && p.step < 0) showProgress(35 + 55 * ease(t, 30), '그리는 중…' + sec);
        else if (p.stage === 'sample') showProgress(35 + 55 * (p.step / p.steps), `그리는 중 ${p.step}/${p.steps}` + sec);
        else if (p.stage === 'decode') showProgress(92, '마무리 중…' + sec);
      } catch (e) { /* 다음 번에 다시 */ }
    }, 500);
  }
  function showProgress(pct, text) {
    const cur = parseFloat($('progBar').style.width) || 0;
    $('progBar').style.width = Math.max(cur, pct).toFixed(1) + '%';  // 뒤로 가지 않게
    $('progText').textContent = text;
  }
  function stopProgress() {
    clearInterval(progTimer); progTimer = null;
    $('progBar').style.width = '100%';
    setTimeout(() => { if (!progTimer) { $('prog').hidden = true; $('progBar').style.width = '0%'; } }, 400);
  }

  // ---------- 모델 고르기: 서버가 이 컴퓨터 사양을 보고 돌릴 수 있는 모델만 켜 준다
  const modelInfo = () => state.models.find((m) => m.id === state.model) || { name: '', time: '' };
  async function loadModels() {
    try {
      const r = await (await fetch('/api/models')).json();
      state.models = r.models;
      const sp = r.spec;
      $('specHint').textContent = `이 컴퓨터: 메모리 ${Math.round(sp.ram_gb)}GB` +
        (sp.gpu ? ` · ${sp.gpu}` + (sp.os === 'Darwin' ? '' : ` ${Math.round(sp.vram_gb)}GB`) : '');
      const box = $('models');
      box.innerHTML = '';
      for (const m of r.models) {
        const b = document.createElement('button');
        b.className = 'model' + (m.state === 'download' ? ' need' : '');
        b.dataset.v = m.id; b.disabled = m.state === 'blocked';
        b.innerHTML = `<span class="m-name">${m.name}</span><span class="m-meta">${m.label} · 한 장 ${m.time}</span>` +
          (m.state === 'blocked' ? `<span class="m-note">${m.reason}</span>` : '') +
          (m.state === 'download' ? `<span class="m-note">내려받기 필요 · ${m.need_text}</span>` : '');
        b.addEventListener('click', () => (m.state === 'download' ? askDownload(m) : pickModel(m.id)));
        box.appendChild(b);
      }
      const cur = r.models.find((m) => m.id === state.model && m.available);
      const first = cur || r.models.find((m) => m.available);
      if (first) { state.model = null; pickModel(first.id, true); }
      else { state.model = null; setStatus(r.models.some((m) => m.state === 'download')
        ? '모델이 없습니다. 왼쪽 "모델"에서 내려받을 모델을 눌러 주세요.' : '이 컴퓨터에서 돌릴 수 있는 모델이 없습니다.'); }
      $('modelBox').hidden = false;
    } catch (e) { /* 파일로 열었으면 서버 없음 */ }
  }
  // ---------- 모델 내려받기
  let dlTimer = null;
  async function askDownload(m) {
    if (dlTimer) return;
    if (!confirm(`${m.name} 모델을 내려받을까요?

크기: ${m.need_text}
인터넷 속도에 따라 수십 분 걸릴 수 있습니다. 받는 동안에도 다른 모델은 쓸 수 있습니다.`)) return;
    const res = await fetch('/api/download?model=' + m.id, { method: 'POST' });
    if (!res.ok) { alert((await res.json()).error); return; }
    $('dl').hidden = false; $('dlBar').style.width = '0%';
    dlTimer = setInterval(pollDownload, 1000);
    pollDownload();
  }
  async function pollDownload() {
    const st = await (await fetch('/api/download/status')).json();
    const pct = st.total ? (100 * st.done) / st.total : 0;
    $('dlBar').style.width = pct.toFixed(1) + '%';
    $('dlText').textContent = `${st.file || ''} 내려받는 중 ${(st.done / 1e9).toFixed(1)} / ${(st.total / 1e9).toFixed(1)}GB (${pct | 0}%)`;
    if (st.active) return;
    clearInterval(dlTimer); dlTimer = null; $('dl').hidden = true;
    if (st.error) alert('내려받기: ' + st.error);
    const done = st.finished ? st.model : null;
    await loadModels();
    if (done) pickModel(done);
  }
  $('dlCancel').addEventListener('click', () => fetch('/api/download/cancel', { method: 'POST' }));

  function pickModel(id, quiet) {
    if (state.busy || id === state.model) return;
    state.model = id; state.seed = 42;
    $('models').querySelectorAll('button').forEach((x) => x.classList.toggle('on', x.dataset.v === id));
    if (!quiet && state.rgba) { state.line = null; run(); }
  }
  // ---------- 프롬프트 수정 (머리줄 버튼 → 창). 변환 서버가 있을 때만 보인다.
  const dlg = $('promptDlg');
  let promptDefaults = { prompt: '', neg: '' };
  function promptChanged() {
    const changed = $('pPrompt').value.trim() !== promptDefaults.prompt || $('pNeg').value.trim() !== promptDefaults.neg;
    $('pState').textContent = changed ? '기본값에서 바뀜' : '기본값';
    $('pState').classList.toggle('changed', changed);
  }
  async function openPrompt() {
    $('pErr').textContent = '';
    try {
      const r = await (await fetch('/api/prompt')).json();
      promptDefaults = { prompt: r.default_prompt, neg: r.default_neg };
      $('pPrompt').value = r.prompt; $('pNeg').value = r.neg;
    } catch (e) { $('pErr').textContent = '프롬프트를 읽지 못했습니다: ' + e.message; }
    promptChanged();
    $('pSaveRun').disabled = !state.rgba || state.busy || !state.model;
    dlg.showModal();
  }
  async function savePrompt(rerun) {
    if (!$('pPrompt').value.trim()) { $('pErr').textContent = '프롬프트가 비어 있습니다. 기본값을 쓰려면 "기본값으로 되돌리기"를 누르세요.'; return; }
    try {
      const res = await fetch('/api/prompt', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt: $('pPrompt').value, neg: $('pNeg').value }) });
      const r = await res.json();
      if (!res.ok) throw new Error(r.error || res.status);
    } catch (e) { $('pErr').textContent = '저장하지 못했습니다: ' + e.message; return; }
    state.promptVer += 1;  // 같은 그림·모델·버전이라도 새 프롬프트로는 다시 변환
    dlg.close();
    if (rerun && state.rgba) { state.line = null; run(); }
    else if (state.rgba) setStatus('프롬프트를 저장했습니다. 다음 변환부터 적용됩니다.');
  }
  $('promptOpen').addEventListener('click', openPrompt);
  $('pPrompt').addEventListener('input', promptChanged);
  $('pNeg').addEventListener('input', promptChanged);
  $('pReset').addEventListener('click', () => { $('pPrompt').value = promptDefaults.prompt; $('pNeg').value = promptDefaults.neg; promptChanged(); });
  $('pCancel').addEventListener('click', () => dlg.close());
  $('pSave').addEventListener('click', () => savePrompt(false));
  $('pSaveRun').addEventListener('click', () => savePrompt(true));

  LD.hasKlein().then((k) => { state.klein = k; if (k) { loadModels(); $('promptOpen').hidden = false; } });
})(window.LD);
