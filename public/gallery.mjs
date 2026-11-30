const NORMAL_EASING = 'cubic-bezier(.645,.045,.355,1)';
const INTERRUPTED_EASING = 'cubic-bezier(.23,1,.32,1)';
const TRANSITION_MS = 1000;
const DWELL_MS = 4160;

/** Mount one editorial gallery. All slide content and navigation remain ordinary HTML. */
export function mountGallery(host) {
  if (!host) return () => {};
  const viewport = host.querySelector('[data-gallery-viewport]');
  const track = host.querySelector('[data-gallery-track]');
  const slides = track ? [...track.children].filter(el => el.matches('.gallery-item')) : [];
  if (!viewport || !track || slides.length < 2) return () => {};
  const dots = [...host.querySelectorAll('[data-gallery-index]')];
  const playButton = host.querySelector('[data-gallery-play]');
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
  const hoverCapable = window.matchMedia('(hover: hover) and (pointer: fine)');
  const signals = new AbortController();
  function listen(el, type, fn, options = {}) {
    el?.addEventListener(type, fn, { ...options, signal: signals.signal });
  }

  // Only two inert edge copies are needed for a continuous last-to-first transition.
  // Their media is decorative and none of their links or IDs enter keyboard navigation.
  function edge(slide) {
    const copy = slide.cloneNode(true);
    copy.removeAttribute('id');
    copy.querySelectorAll('[id]').forEach(el => el.removeAttribute('id'));
    copy.setAttribute('aria-hidden', 'true');
    copy.inert = true;
    copy.dataset.galleryClone = '';
    return copy;
  }
  const leftEdge = edge(slides.at(-1));
  const rightEdge = edge(slides[0]);
  track.prepend(leftEdge);
  track.append(rightEdge);
  const count = slides.length;
  let active = Math.max(0, dots.findIndex(el => el.getAttribute('aria-selected') === 'true'));
  let visibleSlot = slides[active];
  let moving = false;
  let wantsPlay = !reduced.matches;
  let hovering = false;
  let playOverride = false;
  let inView = false;
  let windowActive = true;
  let timer = 0;
  let settleTimer = 0;
  let gesture = null;
  let suppressClickUntil = 0;
  let destroyed = false;
  const wrap = index => (index % count + count) % count;

  function centerX(item) {
    return (viewport.clientWidth - item.offsetWidth) / 2 - item.offsetLeft;
  }
  function renderedX() {
    const transform = getComputedStyle(track).transform;
    return transform === 'none' ? 0 : new DOMMatrixReadOnly(transform).m41;
  }
  function position(x) {
    track.style.transform = 'translate3d(' + x + 'px, 0, 0)';
  }
  function immediate(item) {
    clearTimeout(settleTimer);
    moving = false;
    visibleSlot = item;
    track.style.transition = 'none';
    position(centerX(item));
  }
  function synchronize() {
    slides.forEach((el, i) => {
      const current = i === active;
      el.classList.toggle('is-active', current);
      el.inert = !current;
      el.setAttribute('aria-hidden', String(!current));
    });
    leftEdge.classList.toggle('is-active', active === count - 1);
    rightEdge.classList.toggle('is-active', active === 0);
    dots.forEach((button, i) => {
      button.setAttribute('aria-selected', String(i === active));
      button.tabIndex = i === active ? 0 : -1;
    });
    host.dataset.galleryActive = String(active);
  }
  function schedule() {
    if (destroyed) return;
    clearTimeout(timer);
    const playing = wantsPlay && !reduced.matches && inView && windowActive && !document.hidden && !gesture &&
      (playOverride || (!hovering && !host.contains(document.activeElement)));
    host.dataset.playing = String(playing);
    track.setAttribute('aria-live', playing ? 'off' : 'polite');
    if (playButton) {
      playButton.disabled = reduced.matches;
      playButton.setAttribute('aria-label', reduced.matches ? '减少动态效果已开启，请手动切换' : playing ? '暂停轮播' : '播放轮播');
      playButton.setAttribute('aria-pressed', String(playing));
    }
    if (playing && !moving) timer = window.setTimeout(() => go(active + 1, false), DWELL_MS);
  }
  function settle() {
    if (destroyed) return;
    immediate(slides[active]);
    schedule();
  }
  function go(index, manual, fromDrag = false) {
    if (manual) { wantsPlay = false; playOverride = false; }
    const next = wrap(index);
    if (next === active && !fromDrag && !moving) { schedule(); return; }
    const x = renderedX();
    const interrupted = moving || fromDrag;
    const candidates = [slides[next]];
    if (next === 0) candidates.push(rightEdge);
    if (next === count - 1) candidates.push(leftEdge);
    let target = candidates.reduce((a, b) => Math.abs(centerX(a) - x) <= Math.abs(centerX(b) - x) ? a : b);
    // Directional controls are unambiguous even for two slides, whose edges are equidistant.
    if (!interrupted && index === count && active === count - 1) target = rightEdge;
    else if (!interrupted && index === -1 && active === 0) target = leftEdge;
    visibleSlot = target;
    active = next;
    synchronize();
    clearTimeout(settleTimer);
    if (reduced.matches || Math.abs(x - centerX(target)) < 1) { settle(); return; }
    track.style.transition = 'none';
    position(x);
    void track.offsetWidth;
    moving = true;
    track.style.transition = 'transform ' + TRANSITION_MS + 'ms ' + (interrupted ? INTERRUPTED_EASING : NORMAL_EASING);
    position(centerX(target));
    schedule();
    // Covers interrupted animation events, background tabs, and browser motion overrides.
    settleTimer = window.setTimeout(settle, TRANSITION_MS + 70);
  }

  listen(track, 'transitionend', e => {
    if (moving && e.target === track && e.propertyName === 'transform' && Math.abs(renderedX() - centerX(visibleSlot)) < 1) settle();
  });
  dots.forEach((button, i) => listen(button, 'click', e => { e.preventDefault(); go(i, true); }));
  listen(host.querySelector('[data-gallery-prev]'), 'click', () => go(active-1, true));
  listen(host.querySelector('[data-gallery-next]'), 'click', () => go(active+1, true));
  listen(playButton, 'click', () => {
    wantsPlay = host.dataset.playing !== 'true';
    playOverride = wantsPlay;
    schedule();
  });
  listen(host, 'keydown', e => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    const dot = e.target.closest('[data-gallery-index]');
    const directions = {ArrowRight: active+1, ArrowLeft: active-1, Home: 0, End: count-1};
    if (!(e.key in directions) || ((!dot || !dots.includes(dot)) && !['ArrowRight','ArrowLeft'].includes(e.key))) return;
    e.preventDefault();
    go(directions[e.key], true);
    if (dot || track.contains(e.target)) dots[active]?.focus({preventScroll:true});
  });
  listen(host, 'focusin', () => { playOverride = false; schedule(); });
  listen(host, 'focusout', () => queueMicrotask(() => { if (!destroyed) schedule(); }));
  listen(host, 'pointerenter', e => { if (e.pointerType === 'mouse' && hoverCapable.matches) { hovering = true; schedule(); } });
  listen(host, 'pointerleave', e => { if (e.pointerType === 'mouse') { hovering = false; schedule(); } });
  listen(document, 'visibilitychange', schedule);
  listen(window, 'blur', () => { windowActive = false; schedule(); });
  listen(window, 'focus', () => { windowActive = true; schedule(); });
  listen(reduced, 'change', () => { wantsPlay = false; playOverride = false; settle(); });

  listen(viewport, 'pointerdown', e => {
    if (e.pointerType === 'mouse' || !e.isPrimary || e.target.closest('button')) return;
    gesture = {id:e.pointerId, x:e.clientX, y:e.clientY, start:performance.now(), dx:0, origin:0, horizontal:false};
    schedule();
  });
  listen(viewport, 'pointermove', e => {
    if (!gesture || gesture.id !== e.pointerId) return;
    const dx = e.clientX - gesture.x;
    const dy = e.clientY - gesture.y;
    if (!gesture.horizontal) {
      if (Math.max(Math.abs(dx),Math.abs(dy)) < 8) return;
      if (Math.abs(dy) >= Math.abs(dx)) { gesture = null; schedule(); return; }
      gesture.horizontal = true;
      gesture.origin = renderedX();
      wantsPlay = false;
      clearTimeout(settleTimer);
      moving = false;
      track.style.transition = 'none';
      viewport.setPointerCapture(e.pointerId);
    }
    gesture.dx = dx;
    if (!reduced.matches) position(gesture.origin + Math.max(-viewport.clientWidth, Math.min(viewport.clientWidth, dx)));
  });
  function endGesture(e) {
    if (!gesture || gesture.id !== e.pointerId) return;
    const last = gesture;
    gesture = null;
    if (!last.horizontal) { schedule(); return; }
    const speed = Math.abs(last.dx) / Math.max(1,performance.now()-last.start);
    const advance = e.type === 'pointerup' && (Math.abs(last.dx) > viewport.clientWidth * .15 || (Math.abs(last.dx) > 24 && speed > .35));
    suppressClickUntil = performance.now() + 420;
    go(active + (advance ? -Math.sign(last.dx) : 0), true, true);
  }
  listen(viewport,'pointerup',endGesture);
  listen(viewport,'pointercancel',endGesture);
  listen(viewport, 'lostpointercapture', e => {
    // Touch pointers initially capture the tapped descendant before the viewport takes over.
    if (e.target === viewport) endGesture(e);
  });
  listen(viewport,'click', e => {
    if (performance.now() < suppressClickUntil) { e.preventDefault(); e.stopImmediatePropagation(); }
  }, {capture:true});

  viewport.style.touchAction = 'pan-y pinch-zoom';
  const resize = new ResizeObserver(() => { if (!gesture && !destroyed) settle(); });
  resize.observe(viewport);
  const observer = new IntersectionObserver(([entry]) => {
    inView = entry.isIntersecting && entry.intersectionRatio >= .5;
    schedule();
  }, {threshold:[0,.5]});
  observer.observe(viewport);
  if (host.id) dots.forEach((dot, index) => {
    const panel = slides[index];
    if (!panel) return;
    if (!panel.id) panel.id = host.id + '-panel-' + (index + 1);
    if (!dot.id) dot.id = host.id + '-tab-' + (index + 1);
    panel.setAttribute('role', 'tabpanel');
    dot.setAttribute('aria-controls', panel.id);
    panel.setAttribute('aria-labelledby', dot.id);
  });
  synchronize();
  immediate(slides[active]);
  schedule();
  return () => {
    destroyed = true;
    signals.abort();
    resize.disconnect();
    observer.disconnect();
    clearTimeout(timer);
    clearTimeout(settleTimer);
    leftEdge.remove();
    rightEdge.remove();
    track.style.removeProperty('transition');
    track.style.removeProperty('transform');
    viewport.style.removeProperty('touch-action');
    slides.forEach(slide => { slide.inert = false; slide.removeAttribute('aria-hidden'); });
    host.removeAttribute('data-playing');
    host.removeAttribute('data-gallery-active');
  };
}
