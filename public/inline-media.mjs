// Paired official key visuals follow the mainland homepage's inline playback window.
const preferences = new Map();
let mounted = null;
const icons = {
  play: '<path d="M7 4.8a1 1 0 0 1 1.5-.8l11 7.1a1.1 1.1 0 0 1 0 1.8L8.5 20a1 1 0 0 1-1.5-.8z"/>',
  pause: '<rect x="6" y="4" width="4.3" height="16" rx="1.15"/><rect x="13.7" y="4" width="4.3" height="16" rx="1.15"/>'
};
export function unmountOfficialMedia() {
  if (mounted) { mounted(); mounted = null; }
}
export function mountOfficialMedia(host, asset, name) {
  unmountOfficialMedia();
  const src = asset?.motion?.src;
  if (!host || !/^assets\/[a-z0-9-]+\.mp4$/.test(src || '') || !host.querySelector('img')) return;
  const video = document.createElement('video');
  video.className = 'official-film'; video.muted = true; video.defaultMuted = true;
  video.loop = true; video.playsInline = true; video.preload = 'none'; video.setAttribute('aria-hidden','true');
  const button = document.createElement('button');
  button.className = 'film-control'; button.type = 'button';
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const connection = navigator.connection;
  const listeners = new AbortController();
  const on = (el,type,cb,extra={}) => el?.addEventListener(type,cb,{...extra,signal:listeners.signal});
  let frame = 0, disposed = false, blocked = false, playingRequest = false;
  function updateButton() {
    const paused = video.paused;
    button.setAttribute('aria-label',(paused?'播放':'暂停')+name+'官方主视觉动画');
    if (button.dataset.state !== (paused?'play':'pause')) {
      button.dataset.state = paused?'play':'pause';
      button.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" fill="currentColor">' + icons[button.dataset.state] + '</svg>';
    }
  }
  function update() {
    frame = 0;
    if (disposed) return;
    const rect = host.getBoundingClientRect();
    const inRange = rect.height > 0 && rect.top <= innerHeight - .7 * rect.height && rect.bottom > 0;
    const preference = preferences.get(src);
    const auto = !reduced.matches && !connection?.saveData && !blocked;
    const visible = preference === 'play' ? rect.top < innerHeight && rect.bottom > 0 : inRange;
    if (document.hidden || !visible || preference === 'paused' || (!auto && preference !== 'play')) {
      video.pause(); return;
    }
    if (!video.getAttribute('src')) video.setAttribute('src',src);
    if (video.paused && !playingRequest) {
      playingRequest = true;
      video.play().catch(error => { if (error.name !== 'AbortError') { blocked = true; preferences.delete(src); } }).finally(()=>{ playingRequest=false; });
    }
  }
  function queueUpdate() { if (!frame) frame = requestAnimationFrame(update); }
  on(button,'click',()=>{
    if (!video.paused) { preferences.set(src,'paused'); video.pause(); }
    else { preferences.set(src,'play'); blocked=false; update(); }
  });
  on(video,'playing',()=>{video.classList.add('show-frame');updateButton();});
  on(video,'pause',updateButton);
  on(video,'error',()=>{host.classList.remove('film-available');button.hidden = true;video.hidden = true;blocked=true;preferences.delete(src);});
  on(window,'scroll',queueUpdate,{passive:true}); on(window,'resize',queueUpdate,{passive:true});
  on(document,'visibilitychange',update); on(window,'pagehide',()=>video.pause()); on(window,'pageshow',queueUpdate);
  on(reduced,'change',()=>{preferences.delete(src);if(reduced.matches){video.pause();video.classList.remove('show-frame');}queueUpdate();});
  on(connection,'change',queueUpdate);
  host.classList.add('film-available'); host.append(video,button);updateButton();queueUpdate();
  mounted = ()=>{disposed = true;listeners.abort();cancelAnimationFrame(frame);video.pause();video.removeAttribute('src');video.load();video.remove();button.remove();host.classList.remove('film-available');};
}
