const $ = (selector) => document.querySelector(selector);
const form = $('#searchForm');
const input = $('#query');
const cards = $('#cards');
const template = $('#card');
const profile = $('#profile');
const audio = $('#audio');
const suggestionBox = $('#suggestions');
const pairing = $('#pairing');
const pairingForm = $('#pairingForm');
const pairingPin = $('#pairingPin');
const pairingError = $('#pairingError');
let hls;
let suggestionTimer;

const niceDuration = (seconds) => seconds == null ? 'ライブ・長さ不明' : `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
const qualityNames = { ultra: '超軽量 · 12kbps', lite: '軽量 · 20kbps', standard: '標準 · 48kbps' };

function render(items) {
  cards.replaceChildren();
  for (const item of items) {
    const node = template.content.cloneNode(true);
    const image = node.querySelector('img'); image.alt = ''; image.loading = 'lazy';
    if (item.thumbnail) image.src = item.thumbnail; else image.hidden = true;
    node.querySelector('h3').textContent = item.title;
    node.querySelector('p').textContent = item.channel;
    node.querySelector('small').textContent = niceDuration(item.duration);
    node.querySelector('button').addEventListener('click', () => play(item));
    cards.append(node);
  }
}

async function search(query) {
  $('#resultTitle').textContent = `「${query}」の検索結果`;
  $('#resultMeta').textContent = 'YouTubeの検索順位をそのまま使用';
  cards.innerHTML = '<p class="muted">検索しています…</p>';
  try {
    const res = await fetch(`/api/search?q=${encodeURIComponent(query)}`);
    if (!res.ok) throw new Error();
    const { items } = await res.json();
    render(items);
    if (!items.length) cards.innerHTML = '<p class="muted">結果がありません。</p>';
  } catch { cards.innerHTML = '<p class="muted">検索できませんでした。PC側の接続とyt-dlpを確認してください。</p>'; }
}

async function play(item) {
  $('#nowPlaying').querySelector('.eyebrow').textContent = 'PCで低帯域用に変換中';
  $('#nowPlaying h1').textContent = item.title;
  $('#nowPlaying .muted').textContent = `${item.channel} · ${qualityNames[profile.value]}`;
  $('#playerBox').hidden = false; $('#playerState').textContent = '最初の4秒を準備しています…';
  try {
    const res = await fetch(`/api/prepare/${item.id}`, {method: 'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({profile: profile.value})});
    if (!res.ok) throw new Error();
    const job = await res.json();
    await waitForReady(job.key);
    const url = `${job.playlist}?v=${Date.now()}`;
    if (hls) { hls.destroy(); hls = null; }
    if (audio.canPlayType('application/vnd.apple.mpegurl')) audio.src = url;
    else if (window.Hls?.isSupported()) { hls = new Hls({maxBufferLength: 20}); hls.loadSource(url); hls.attachMedia(audio); }
    else throw new Error('HLS非対応');
    audio.play().catch(() => {}); $('#playerState').textContent = '再生中 · 低速回線向けに最適化';
  } catch { $('#playerState').textContent = '準備に失敗しました。yt-dlp更新後に再試行してください。'; }
}

async function waitForReady(key) {
  for (let i = 0; i < 90; i++) {
    const status = await fetch(`/api/status/${key}`).then(r => r.json());
    if (status.state === 'ready') return;
    if (status.state === 'failed') throw new Error(status.message);
    await new Promise(resolve => setTimeout(resolve, 1000));
  }
  throw new Error('timeout');
}

form.addEventListener('submit', (event) => { event.preventDefault(); const q = input.value.trim(); if (q) { suggestionBox.hidden = true; search(q); } });
input.addEventListener('input', () => {
  clearTimeout(suggestionTimer);
  const term = input.value.trim();
  if (!term) { suggestionBox.hidden = true; return; }
  suggestionTimer = setTimeout(() => loadSuggestions(term), 180);
});
input.addEventListener('blur', () => setTimeout(() => { suggestionBox.hidden = true; }, 150));

async function loadSuggestions(term) {
  try {
    const response = await fetch(`/api/suggest?q=${encodeURIComponent(term)}`);
    if (!response.ok) throw new Error();
    const { items } = await response.json();
    if (input.value.trim() !== term || !items.length) { suggestionBox.hidden = true; return; }
    suggestionBox.replaceChildren();
    for (const [index, item] of items.entries()) {
      const button = document.createElement('button'); button.type = 'button';
      if (item.thumbnail && index < 3) { const image = document.createElement('img'); image.loading = 'lazy'; image.src = item.thumbnail; image.alt = ''; button.append(image); }
      button.append(document.createTextNode(item.label));
      button.addEventListener('click', () => { input.value = item.label; suggestionBox.hidden = true; search(item.label); });
      suggestionBox.append(button);
    }
    suggestionBox.hidden = false;
  } catch { suggestionBox.hidden = true; }
}
profile.addEventListener('change', () => $('#qualityLabel').textContent = qualityNames[profile.value]);
render([{title:'作業用BGM',channel:'検索して低速モードで再生',duration:null,thumbnail:''},{title:'ニュース',channel:'検索候補',duration:null,thumbnail:''},{title:'ポッドキャスト',channel:'検索候補',duration:null,thumbnail:''}]);

async function checkPairing() {
  try {
    const { paired } = await fetch('/api/auth/status', {cache: 'no-store'}).then(response => response.json());
    if (paired) { document.body.classList.remove('locked'); pairing.hidden = true; return; }
  } catch { /* Keep the lock screen when the relay is unreachable. */ }
  pairing.hidden = false; pairingPin.focus();
}

pairingForm.addEventListener('submit', async (event) => {
  event.preventDefault(); pairingError.textContent = '';
  try {
    const response = await fetch('/api/pair', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: pairingPin.value})});
    if (!response.ok) throw new Error();
    document.body.classList.remove('locked'); pairing.hidden = true; pairingPin.value = '';
  } catch { pairingError.textContent = 'PINを確認して、少し待ってから再試行してください。'; pairingPin.select(); }
});

checkPairing();
