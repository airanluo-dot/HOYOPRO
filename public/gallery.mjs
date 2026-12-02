export { galleryControls } from './gallery-controls.mjs';

const DWELL_MS = 6150;
const TRANSITION_MS = 1000;
const SCROLL_IDLE_MS = 200;
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

function bookend(slide) {
  const copy = slide.cloneNode(true);
  copy.removeAttribute('id');
  for (const el of copy.querySelectorAll('[id]')) el.removeAttribute('id');
  copy.dataset.galleryClone = '';
  copy.setAttribute('aria-hidden', 'true');
  copy.inert = true;
  return copy;
}

function gutter(neighbor, side) {
  // The narrow space beside a seam target shows the same neighbor that will appear
  // after we rebase to its real card. Clipping keeps it outside the native snap range.
  const element = document.createElement('div');
  element.setAttribute('aria-hidden', 'true');
  element.inert = true;
  Object.assign(element.style,{flex:'0 0 0px', position:'relative', overflow:'clip'});
  const preview = bookend(neighbor);
  preview.classList.remove('is-active');
  Object.assign(preview.style,{position:'absolute', insetBlock:'0', overflow:'clip'});
  preview.style[side] = '0';
  preview.style.setProperty('--gallery-weight','0');
  element.append(preview);
  return element;
}

/** Mount a looping, native-snap gallery. The returned cleanup also snapshots playback for a redraw. */
export function mountGallery(host, {dwellMs = DWELL_MS, transitionMs = TRANSITION_MS, state} = {}) {
  const viewport = host?.querySelector('[data-gallery-viewport]');
  const track = viewport?.querySelector('[data-gallery-track]');
  const slides = track ? [...track.children].filter(el => el.matches('.gallery-item')) : [];
  const count = slides.length;
  if (count < 2) return () => undefined;

  const dots = [...host.querySelectorAll('[data-gallery-index]')];
  const play = host.querySelector('[data-gallery-play]');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const listeners = new AbortController();
  function on(element, type, fn, options) {
    element?.addEventListener(type, fn, {...options, signal:listeners.signal});
  }

  const start = gutter(slides[count - 2], 'right'), end = gutter(slides[1], 'left');
  const left = bookend(slides[count - 1]), right = bookend(slides[0]);
  const slots = [left, ...slides, right];
  const logical = slot => (slot + count - 1) % count;
  track.prepend(start, left);
  track.append(right, end);

  const selected = dots.findIndex(el => el.getAttribute('aria-selected') === 'true');
  let index = clamp(state?.index ?? Math.max(0, selected), 0, count - 1);
  let elapsed = clamp(state?.elapsed ?? 0, 0, dwellMs);
  let wantsPlay = state?.wantsPlay ?? !reduced.matches;
  let visible = false, foreground = true, destroyed = false, scrolling = false;
  let offsets = [], lastWritten = NaN, motion = null;
  let clockStarted = null, clockFrame = 0, motionFrame = 0, settleTimer = 0;
  let inputUntil = 0;
  let observer, viewThreshold;

  function select(next) {
    index = next;
    host.dataset.galleryActive = String(next);
    slides.forEach((slide, i) => {
      const current = i === next;
      slide.classList.toggle('is-active', current);
      slide.inert = !current;
      slide.setAttribute('aria-hidden', String(!current));
    });
    left.classList.toggle('is-active', next === count - 1);
    right.classList.toggle('is-active', next === 0);
    dots.forEach((dot, i) => {
      dot.setAttribute('aria-selected', String(i === next));
      dot.tabIndex = i === next ? 0 : -1;
      if (i !== next) dot.style.removeProperty('--gallery-progress');
    });
    paintClock();
  }

  // Interpolate between measured snap positions so dragging, inertia and scripted travel
  // all morph the same two indicators. Duplicate slots feed the same logical indicator.
  function paintPosition(x) {
    let low = offsets.findIndex(v => v > x);
    if (low === -1) low = offsets.length - 1;
    low = Math.max(0, low - 1);
    const position = low + clamp((x - offsets[low]) / (offsets[low + 1] - offsets[low] || 1), 0, 1);
    slots.forEach((slide, slot) => {
      const distance = clamp(slot - position, -1, 1);
      slide.style.setProperty('--gallery-distance', String(distance));
      slide.style.setProperty('--gallery-weight', String(1 - Math.abs(distance)));
    });
    dots.forEach((dot, i) => {
      const difference = Math.abs(position - (i + 1));
      const weight = 1 - clamp(Math.min(difference, Math.abs(count - difference)), 0, 1);
      dot.style.setProperty('--gallery-weight', String(weight));
    });
    return Math.round(position);
  }
  function writePosition(x) {
    viewport.scrollTo({left:x, behavior:'instant'});
    lastWritten = viewport.scrollLeft;
    paintPosition(lastWritten);
  }

  function elapsedNow(now = performance.now()) {
    return clamp(elapsed + (clockStarted === null ? 0 : Math.max(0, now - clockStarted)), 0, dwellMs);
  }
  function paintClock() {
    dots[index]?.style.setProperty('--gallery-progress', String(elapsedNow() / dwellMs));
  }
  function stopClock() {
    elapsed = elapsedNow();
    clockStarted = null;
    cancelAnimationFrame(clockFrame);
    clockFrame = 0;
    paintClock();
  }
  function tick() {
    clockFrame = 0;
    if (clockStarted === null) return;
    paintClock();
    if (elapsedNow() >= dwellMs) changeBy(1, false);
    else clockFrame = requestAnimationFrame(tick);
  }
  function playback() {
    const playing = wantsPlay && visible && foreground && !document.hidden;
    host.dataset.playing = String(playing);
    track.setAttribute('aria-live', playing ? 'off' : 'polite');
    if (play) {
      play.setAttribute('aria-pressed', String(playing));
      play.setAttribute('aria-label', playing ? '暂停轮播' : '播放轮播');
    }
    if (!playing || motion || scrolling) stopClock();
    else if (clockStarted === null) {
      clockStarted = performance.now();
      clockFrame = requestAnimationFrame(tick);
    }
  }

  function enableSnap() {
    viewport.style.removeProperty('scroll-snap-type');
  }
  function cancelMotion() {
    cancelAnimationFrame(motionFrame);
    motionFrame = 0;
    motion = null;
  }
  function settle(slot) {
    clearTimeout(settleTimer);
    cancelMotion();
    scrolling = false;
    const next = logical(slot);
    if (next !== index) { stopClock(); elapsed = 0; select(next); }
    // Return a seam copy to its identical real card before accepting another gesture.
    viewport.style.scrollSnapType = 'none';
    writePosition(offsets[next + 1]);
    enableSnap();
    playback();
  }

  function travel(slot, manual, shift = 0) {
    clearTimeout(settleTimer);
    cancelMotion();
    stopClock();
    if (manual) wantsPlay = false;
    scrolling = false;
    viewport.style.scrollSnapType = 'none';
    if (shift) writePosition(viewport.scrollLeft + shift);
    const from = viewport.scrollLeft;
    const to = offsets[slot];
    const next = logical(slot);
    if (reduced.matches || transitionMs <= 0 || Math.abs(from - to) < 1) {
      if (index !== next || !manual) elapsed = 0;
      settle(slot);
      return;
    }
    const started = performance.now();
    motion = {slot};
    playback();
    function animate(now) {
      if (!motion || destroyed) return;
      const t = clamp((now - started) / transitionMs, 0, 1);
      const eased = t < .5 ? 2 * t * t : 1 - 2 * (1 - t) ** 2;
      writePosition(from + (to - from) * eased);
      if (t >= .5 && index !== next) { elapsed = 0; select(next); }
      if (t >= 1) settle(slot);
      else motionFrame = requestAnimationFrame(animate);
    }
    motionFrame = requestAnimationFrame(animate);
  }

  function changeBy(step, manual) {
    const origin = motion?.slot ?? index + 1;
    let target = origin + step;
    let shift = 0;
    if (target < 0) {
      shift = offsets[count] - offsets[0];
      target += count;
    } else if (target >= slots.length) {
      shift = offsets[1] - offsets[count + 1];
      target -= count;
    }
    travel(target, manual, shift);
  }
  function goTo(next) {
    let target = next + 1;
    for (const edge of [0, slots.length - 1]) {
      if (logical(edge) === next && Math.abs(offsets[edge] - viewport.scrollLeft) < Math.abs(offsets[target] - viewport.scrollLeft)) target = edge;
    }
    travel(target, true);
  }

  function finishNative() {
    if (!scrolling || destroyed || motion) return;
    settle(paintPosition(viewport.scrollLeft));
  }
  function onScroll() {
    if (destroyed || !offsets.length || motion) return;
    const x = viewport.scrollLeft;
    // Fractional card widths can round differently when WebKit restores native snapping.
    if (Math.abs(x - lastWritten) < 2 && !scrolling) return;
    const userInput = performance.now() < inputUntil;
    if (userInput) wantsPlay = false;
    if (!scrolling) {
      scrolling = true;
      playback();
    }
    paintPosition(x);
    clearTimeout(settleTimer);
    settleTimer = setTimeout(finishNative, SCROLL_IDLE_MS);
  }
  // Do not cancel wheel/touch defaults: macOS supplies horizontal inertia and vertical
  // input continues to the page. A native gesture may interrupt an automatic transition.
  function interrupt() {
    inputUntil = performance.now() + 500;
    if (!motion) return;
    cancelMotion();
    wantsPlay = false;
    scrolling = true;
    enableSnap();
    playback();
    settleTimer = setTimeout(finishNative, SCROLL_IDLE_MS);
  }
  on(viewport,'wheel',event => {
    if (!event.ctrlKey && (Math.abs(event.deltaX) > Math.abs(event.deltaY) || event.shiftKey)) interrupt();
  },{passive:true});
  let touchStart = null;
  on(viewport,'touchstart',event => {
    touchStart = event.touches.length === 1 ? event.touches[0] : null;
    if (touchStart) inputUntil = performance.now() + 500;
  },{passive:true});
  on(viewport,'touchmove',event => {
    if (!touchStart || event.touches.length !== 1) return;
    const dx = event.touches[0].clientX - touchStart.clientX;
    const dy = event.touches[0].clientY - touchStart.clientY;
    if (Math.abs(dx) > Math.abs(dy)) interrupt();
  },{passive:true});
  on(viewport,'scroll',onScroll,{passive:true});
  on(viewport,'scrollend',finishNative);

  function observeVisibility() {
    // A tall card can still play in a short landscape window.
    const threshold = .5 * Math.min(1, innerHeight / Math.max(1, viewport.clientHeight));
    if (threshold === viewThreshold) return;
    viewThreshold = threshold;
    observer?.disconnect();
    observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting && entry.intersectionRatio >= threshold;
      host.dataset.galleryVisible = String(visible);
      playback();
    }, {threshold:[0,threshold]});
    observer.observe(viewport);
  }
  function measure() {
    if (destroyed) return;
    observeVisibility();
    const width = viewport.clientWidth;
    const gap = parseFloat(getComputedStyle(track).columnGap) || 0;
    const alignStart = getComputedStyle(slides[0]).scrollSnapAlign.includes('start');
    const padding = getComputedStyle(viewport).scrollPaddingLeft;
    const startInset = (parseFloat(padding) || 0) * (padding.endsWith('%') ? width / 100 : 1);
    const inset = item => alignStart ? startInset : (width - item.getBoundingClientRect().width) / 2;
    start.style.flexBasis = Math.max(0, inset(left) - gap) + 'px';
    end.style.flexBasis = Math.max(0, width - inset(right) - right.getBoundingClientRect().width - gap) + 'px';
    for (const [edge, neighbor] of [[start,slides[count-2]],[end,slides[1]]]) {
      const preview = edge.firstElementChild;
      preview.style.width = neighbor.getBoundingClientRect().width + 'px';
      preview.style.borderRadius = getComputedStyle(neighbor).borderRadius;
    }
    const viewportLeft = viewport.getBoundingClientRect().left + viewport.clientLeft;
    const x = viewport.scrollLeft;
    const previous = offsets;
    offsets = slots.map(item => item.getBoundingClientRect().left - viewportLeft + x - inset(item));
    if (previous.length !== offsets.length || offsets.some((v,i) => Math.abs(v - previous[i]) > .25)) settle(motion?.slot ?? index + 1);
  }

  dots.forEach((dot,i) => on(dot,'click',() => goTo(i)));
  on(host.querySelector('[data-gallery-prev]'),'click',() => changeBy(-1,true));
  on(host.querySelector('[data-gallery-next]'),'click',() => changeBy(1,true));
  on(play,'click',() => { wantsPlay = host.dataset.playing !== 'true'; playback(); });
  on(host,'keydown',e => {
    if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
    const current = motion ? logical(motion.slot) : index;
    const targetTab = e.target.closest('[data-gallery-index]');
    let next;
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
      const step = e.key === 'ArrowRight' ? 1 : -1;
      next = (current + step + count) % count;
      changeBy(step, true);
    } else if (targetTab && (e.key === 'Home' || e.key === 'End')) {
      next = e.key === 'Home' ? 0 : count - 1;
      goTo(next);
    } else return;
    e.preventDefault();
    if (targetTab || track.contains(e.target)) dots[next]?.focus({preventScroll:true});
  });
  on(host,'focusin',event => {
    if (event.target !== play && event.target.matches(':focus-visible')) {
      wantsPlay = false;
      playback();
    }
  });
  on(document,'visibilitychange',playback);
  on(window,'blur',() => { foreground = false; playback(); });
  on(window,'focus',() => { foreground = true; playback(); });
  on(window,'resize',measure);
  on(reduced,'change',() => {
    if (reduced.matches) wantsPlay = false;
    settle(motion?.slot ?? index + 1);
  });

  slides.forEach((slide, i) => {
    const dot = dots[i];
    if (!dot || !host.id) return;
    slide.id ||= host.id + '-panel-' + (i + 1);
    dot.id ||= host.id + '-tab-' + (i + 1);
    slide.setAttribute('role','tabpanel');
    slide.setAttribute('aria-labelledby',dot.id);
    dot.setAttribute('aria-controls',slide.id);
  });

  select(index);
  measure();
  const resize = new ResizeObserver(measure);
  resize.observe(viewport);
  resize.observe(slides[0]);
  return () => {
    const saved = {index:motion ? logical(motion.slot) : index, elapsed:motion ? 0 : elapsedNow(), wantsPlay};
    destroyed = true;
    stopClock();
    cancelMotion();
    clearTimeout(settleTimer);
    listeners.abort();
    resize.disconnect();
    observer.disconnect();
    enableSnap();
    start.remove(); left.remove(); right.remove(); end.remove();
    for (const slide of slides) {
      slide.inert = false;
      slide.removeAttribute('aria-hidden');
      slide.style.removeProperty('--gallery-distance');
      slide.style.removeProperty('--gallery-weight');
    }
    for (const dot of dots) {
      dot.style.removeProperty('--gallery-progress');
      dot.style.removeProperty('--gallery-weight');
    }
    track.removeAttribute('aria-live');
    delete host.dataset.playing;
    delete host.dataset.galleryActive;
    delete host.dataset.galleryVisible;
    return saved;
  };
}
