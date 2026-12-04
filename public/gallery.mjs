export { galleryControls } from './gallery-controls.mjs';

const DWELL_MS = 6150;
const TRANSITION_MS = 1000;
const SCROLL_IDLE_MS = 200;
const SNAP_TOLERANCE = 1.5;
const GUARD_REST_MS = 700;
const WHEEL_IDLE_MS = 220;
function gestureAxis(x, y) {
  const across = Math.abs(x), down = Math.abs(y);
  if (down >= 6 && down >= across) return 'vertical';
  if (across >= 14 && across >= down * 1.5) return 'horizontal';
  return '';
}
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

function gutter() {
  const element = document.createElement('div');
  element.setAttribute('aria-hidden', 'true');
  element.style.flex = '0 0 0px';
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

  // Identical cycles leave runway around the current card in both directions.
  const start = gutter(), end = gutter();
  const leading = slides.map(bookend), trailing = slides.map(bookend);
  const slots = [...leading, ...slides, ...trailing];
  const logical = slot => slot % count;
  const original = slot => count + logical(slot);
  track.prepend(start, ...leading);
  track.append(...trailing, end);

  const selected = dots.findIndex(el => el.getAttribute('aria-selected') === 'true');
  let index = clamp(state?.index ?? Math.max(0, selected), 0, count - 1);
  let wantsPlay = state?.wantsPlay ?? !reduced.matches;
  let visible = false, foreground = true, destroyed = false, scrolling = false;
  let gestureHandoff = false, nativeTouch = false;
  let offsets = [], bounds = [], lastWritten = NaN, motion = null;
  let motionFrame = 0, settleTimer = 0;
  const nativeScrollEnd = 'onscrollend' in viewport;
  let lastHorizontalInput = -Infinity, revision = 0, touchStart = null;
  let wheelAxis = '', wheelX = 0, wheelY = 0, wheelAt = -Infinity, wheelTimer = 0;
  let touchAxis = '', savedOverflow, savedOverscroll;
  let guardPending = false, guardTimer = 0;
  let observer, viewThreshold, warmed = false;

  const captions = slots.map(slide => ({element:slide.querySelector('.gallery-title'), distance:NaN}));
  const indicators = dots.map(element => ({element, weight:NaN, shift:NaN}));
  let paintedSelection = -1, accessibleSlot = -1, paintedPosition = NaN;

  // One compositor animation both paints the fill and tells us when to advance.
  const fill = document.createElement('span');
  fill.className = 'gallery-progress';
  const fillWindow = document.createElement('span');
  fillWindow.className = 'gallery-fill-window';
  fillWindow.append(fill);
  const clock = fill.animate([{transform:'translateX(-100%)'}, {transform:'translateX(calc(var(--gallery-mark-width) - 100%))'}],
    {duration:dwellMs, fill:'both'});
  clock.pause();
  clock.currentTime = clamp(state?.elapsed ?? 0, 0, dwellMs);
  clock.onfinish = () => {
    if (!destroyed && host.dataset.playing === 'true' && !motion && !scrolling && clock.playState === 'finished') changeBy(1,false);
  };

  function select(next, physicalSlot = count + next) {
    if (physicalSlot !== accessibleSlot) {
      const old = slots[accessibleSlot];
      if (old) {
        old.inert = true;
        old.setAttribute('aria-hidden', 'true');
        if (dots[index] && slides[index].id) dots[index].setAttribute('aria-controls',slides[index].id);
      } else {
        for (const slide of slides) {
          slide.inert = true;
          slide.setAttribute('aria-hidden','true');
        }
      }
      const active = slots[physicalSlot];
      active.inert = false;
      active.setAttribute('aria-hidden','false');
      if (active.id && dots[next]) dots[next].setAttribute('aria-controls',active.id);
      accessibleSlot = physicalSlot;
    }
    if (next === paintedSelection) return;
    const previous = paintedSelection;
    index = paintedSelection = next;
    host.dataset.galleryActive = String(next);
    slides.forEach((slide, i) => {
      if (previous !== -1 && i !== next && i !== previous) return;
      const current = i === next;
      if (dots[i]) {
        dots[i].setAttribute('aria-selected', String(current));
        dots[i].tabIndex = current ? 0 : -1;
      }
    });
    slots.forEach((slide, slot) => {
      const i = logical(slot);
      if (previous === -1 || i === next || i === previous) slide.classList.toggle('is-active', i === next);
    });
    dots[next]?.firstElementChild?.append(fillWindow);
  }

  // Interpolate between measured snap positions so dragging, inertia and scripted travel
  // all morph the same two indicators. Duplicate slots feed the same logical indicator.
  function paintPosition(x) {
    let low = offsets.findIndex(v => v > x);
    if (low === -1) low = offsets.length - 1;
    low = Math.max(0, low - 1);
    const fraction = clamp((x - offsets[low]) / (offsets[low + 1] - offsets[low] || 1), 0, 1);
    const position = low + fraction;
    if (position === paintedPosition) return Math.round(position);
    paintedPosition = position;
    captions.forEach((caption, slot) => {
      const distance = clamp(slot - position, -1, 1);
      if (caption.element && distance !== caption.distance) {
        caption.element.style.setProperty('--gallery-distance', String(distance));
        caption.distance = distance;
      }
    });
    // The extra pill width is shared by the two adjacent tabs, including last → first.
    // Move later targets by the cumulative share without changing the control bar's layout.
    const from = logical(low), to = logical(low + 1);
    let shift = 0;
    indicators.forEach((indicator, i) => {
      const weight = i === from ? 1 - fraction : i === to ? fraction : 0;
      if (weight !== indicator.weight) {
        indicator.element.toggleAttribute('data-gallery-morph', weight > 0 && weight < 1);
        indicator.element.style.setProperty('--gallery-weight', String(weight));
        indicator.weight = weight;
      }
      if (shift !== indicator.shift) {
        indicator.element.style.setProperty('--gallery-shift', String(shift));
        indicator.shift = shift;
      }
      shift += weight;
    });
    return Math.round(position);
  }
  function writePosition(x) {
    viewport.scrollTo({left:x, behavior:'instant'});
    lastWritten = viewport.scrollLeft;
    paintPosition(lastWritten);
  }

  function playback() {
    const playing = wantsPlay && visible && foreground && !document.hidden;
    if (motion || scrolling) host.dataset.galleryMoving = motion || nativeTouch ? 'cards' : 'scroll';
    else delete host.dataset.galleryMoving;
    if (host.dataset.playing !== String(playing)) {
      host.dataset.playing = String(playing);
      track.setAttribute('aria-live', playing ? 'off' : 'polite');
      if (play) {
        play.setAttribute('aria-pressed', String(playing));
        play.setAttribute('aria-label', playing ? '暂停轮播' : '播放轮播');
      }
    }
    if (!playing || motion || scrolling) {
      if (clock.playState !== 'paused') {
        const time = clock.currentTime;
        clock.pause();
        clock.currentTime = time;
      }
    } else if (clock.playState !== 'running') {
      if (clock.currentTime >= dwellMs) changeBy(1,false);
      else clock.play();
    }
  }

  function enableSnap() {
    viewport.style.removeProperty('scroll-snap-type');
  }
  function travelPosition() {
    const {from,to,animation} = motion;
    const t = clamp(animation.currentTime / transitionMs, 0, 1);
    const eased = t < .5 ? 2 * t * t : 1 - 2 * (1 - t) ** 2;
    return from + (to - from) * eased;
  }
  // A passive wheel/touch event may arrive after native scrolling has already
  // moved the rail. Read the rendered card once when handing control back.
  function visiblePosition() {
    const slot = motion.slot;
    const viewportLeft = viewport.getBoundingClientRect().left + viewport.clientLeft;
    return bounds[slot].left - (slots[slot].getBoundingClientRect().left - viewportLeft);
  }
  function cancelMotion(handoff = false) {
    if (!motion) return;
    const x = handoff ? visiblePosition() : null;
    cancelAnimationFrame(motionFrame);
    for (const animation of motion.animations.values()) animation.cancel();
    motion = null;
    if (handoff) writePosition(x);
  }
  function selectSlot(slot) {
    const next = logical(slot);
    if (next !== index) clock.currentTime = 0;
    select(next,slot);
  }
  function invalidateRest() {
    revision++;
    clearTimeout(settleTimer);
  }
  function placeOriginal(slot) {
    clearGuard();
    invalidateRest();
    cancelMotion();
    scrolling = false;
    gestureHandoff = false;
    selectSlot(original(slot));
    viewport.style.scrollSnapType = 'none';
    writePosition(offsets[original(slot)]);
    enableSnap();
    playback();
  }

  // Keep the scrollport parked on its duplicate while a gesture or its inertia is
  // active. Decode the matching originals (including both peeks) before exchanging
  // two visually identical positions. Check again after every asynchronous wait.
  async function rebaseAtRest(slot) {
    if (slot === original(slot) || destroyed || motion || scrolling || touchStart) return;
    if (slots[slot].contains(document.activeElement)) return;
    if (Math.abs(viewport.scrollLeft - offsets[slot]) > SNAP_TOLERANCE) return;
    const remaining = SCROLL_IDLE_MS - (performance.now() - lastHorizontalInput);
    if (remaining > 0) {
      clearTimeout(settleTimer);
      settleTimer = setTimeout(() => rebaseAtRest(slot), remaining);
      return;
    }
    const ticket = ++revision;
    const destination = original(slot);
    const images = [];
    for (const card of slots.slice(destination - 1, destination + 2)) {
      for (const image of card.querySelectorAll('img')) {
        if (image.loading === 'lazy') image.loading = 'eager';
        images.push(image.decode().catch(() => {}));
      }
    }
    await Promise.all(images);
    if (ticket !== revision || destroyed || motion || scrolling || touchStart || slots[slot].contains(document.activeElement)) return;
    if (performance.now() - lastHorizontalInput < SCROLL_IDLE_MS) {
      rebaseAtRest(slot);
      return;
    }
    const residual = viewport.scrollLeft - offsets[slot];
    if (Math.abs(residual) <= SNAP_TOLERANCE) {
      writePosition(offsets[destination] + residual);
      selectSlot(destination);
      lastHorizontalInput = -Infinity;
    }
  }
  function finishTravel(slot) {
    cancelMotion();
    writePosition(offsets[slot]);
    selectSlot(slot);
    enableSnap();
    playback();
    rebaseAtRest(slot);
  }

  function travel(slot, manual, shift = 0) {
    clearGuard();
    invalidateRest();
    cancelMotion(true);
    if (manual) wantsPlay = false;
    viewport.style.scrollSnapType = 'none';
    if (scrolling) writePosition(viewport.scrollLeft);
    scrolling = false;
    gestureHandoff = false;
    if (shift) writePosition(viewport.scrollLeft + shift);
    const from = viewport.scrollLeft;
    const to = offsets[slot];
    const next = logical(slot);
    if (reduced.matches || transitionMs <= 0 || Math.abs(from - to) < 1) {
      if (index !== next || !manual) clock.currentTime = 0;
      placeOriginal(slot);
      return;
    }
    // Linear Bézier x controls make the two halves exactly t² and 1 − (1 − t)².
    // Move the artwork on the compositor. Commit native scroll once at the end
    // (or at its visible position if a new gesture takes over).
    const shiftX = from - to;
    const keyframes = [
      {transform:'translateX(0px)', easing:'cubic-bezier(.333333333,0,.666666667,.333333333)'},
      {transform:'translateX(' + shiftX / 2 + 'px)', easing:'cubic-bezier(.333333333,.666666667,.666666667,1)'},
      {transform:'translateX(' + shiftX + 'px)'}
    ];
    // In a looping gallery the track can be tens of thousands of pixels wide.
    // Composite only the cards that cross the viewport, including both peeks.
    const left = Math.min(from,to), right = Math.max(from,to) + viewport.clientWidth;
    const animations = new Map();
    slots.forEach((card,i) => {
      if (bounds[i].right > left && bounds[i].left < right)
        animations.set(card,card.animate(keyframes,{duration:transitionMs, fill:'both'}));
    });
    const animation = animations.get(slots[slot]);
    motion = {slot,from,to,animation,animations};
    playback();
    function animate() {
      paintPosition(travelPosition());
      if (animation.currentTime >= transitionMs / 2 && index !== next) selectSlot(slot);
      if (animation.currentTime >= transitionMs) finishTravel(slot);
      else motionFrame = requestAnimationFrame(animate);
    }
    motionFrame = requestAnimationFrame(animate);
  }

  function changeBy(step, manual) {
    const origin = motion?.slot ?? paintPosition(viewport.scrollLeft);
    let target = origin + step;
    let shift = 0;
    if (target < 0 || target >= slots.length) {
      shift = offsets[original(origin)] - offsets[origin];
      target = original(origin) + step;
    }
    travel(target, manual, shift);
  }
  function goTo(next) {
    let target = count + next;
    const x = motion ? visiblePosition() : viewport.scrollLeft;
    for (const copy of [next, next + 2 * count]) {
      if (Math.abs(offsets[copy] - x) < Math.abs(offsets[target] - x)) target = copy;
    }
    travel(target, true);
  }

  function finishNative() {
    if (!scrolling || destroyed || motion) return;
    const x = viewport.scrollLeft, slot = paintPosition(x);
    if (gestureHandoff) {
      if (touchStart || performance.now() - lastHorizontalInput < SCROLL_IDLE_MS) {
        awaitNativeEnd();
        return;
      }
      // Restoring mandatory snap between cards would jump to the last target.
      // Let the user finish, then settle the native rail before re-enabling it.
      if (Math.abs(x - offsets[slot]) > SNAP_TOLERANCE) {
        viewport.scrollTo({left:offsets[slot], behavior:reduced.matches ? 'instant' : 'smooth'});
        awaitNativeEnd();
        return;
      }
      gestureHandoff = false;
      enableSnap();
    }
    scrolling = false;
    selectSlot(slot);
    playback();
    rebaseAtRest(slot);
  }
  function awaitNativeEnd() {
    if (gestureHandoff || !nativeScrollEnd) {
      clearTimeout(settleTimer);
      if (!gestureHandoff || !touchStart) settleTimer = setTimeout(finishNative, SCROLL_IDLE_MS);
    } else if (wantsPlay) {
      // An unclaimed native adjustment can produce a scroll without scrollend.
      // Release the transient clock hold, leaving the browser's position alone.
      clearTimeout(settleTimer);
      settleTimer = setTimeout(() => {
        if (scrolling && wantsPlay && !motion) { scrolling = false; playback(); }
      }, SCROLL_IDLE_MS);
    }
  }
  function clearGuard() {
    guardPending = false;
    clearTimeout(guardTimer);
  }
  function observeGuardRest(x = viewport.scrollLeft) {
    if (!guardPending) return;
    clearTimeout(guardTimer);
    if (touchStart || document.hidden) return;
    guardTimer = setTimeout(() => {
      if (!guardPending || destroyed || motion) return;
      const position = viewport.scrollLeft;
      if (Math.abs(position - x) > .5) { observeGuardRest(position); return; }
      clearGuard();
      const slot = paintPosition(position);
      if (Math.abs(position - offsets[slot]) <= SNAP_TOLERANCE) {
        finishNative();
      } else if (getComputedStyle(viewport).scrollSnapType !== 'none') {
        // WebKit can deliver scrollend off-grid after its native scroll origin
        // changed during momentum. Recover only this transfer, after input and
        // the position are both quiet; ordinary gestures use native snap alone.
        viewport.scrollTo({left:offsets[slot], behavior:reduced.matches ? 'instant' : 'smooth'});
      }
    }, GUARD_REST_MS);
  }
  function guardEdges() {
    const x = viewport.scrollLeft;
    if (!offsets.length) return x;
    // A stream of wheel/momentum packets need never reach an aligned rest point.
    // Replenish its runway well before the visible neighbor would be the end gutter.
    // This transfers only a whole cycle, including the exact between-card fraction.
    const cycle = offsets[count] - offsets[0];
    const safe = cycle / 2;
    const shift = x < offsets[0] + safe ? cycle : x > offsets.at(-1) - safe ? -cycle : 0;
    if (!shift) return x;
    invalidateRest();
    guardPending = true;
    const snap = viewport.style.scrollSnapType;
    viewport.style.scrollSnapType = 'none';
    writePosition(x + shift);
    viewport.style.scrollSnapType = snap;
    const shifted = viewport.scrollLeft;
    selectSlot(paintPosition(shifted));
    return shifted;
  }
  function onScroll() {
    if (destroyed || !offsets.length || motion) return;
    const x = guardEdges();
    if (guardPending) observeGuardRest(x);
    // Fractional card widths can round differently when WebKit restores native snapping.
    if (Math.abs(x - lastWritten) < 2 && !scrolling) return;
    if (wantsPlay && (savedOverflow !== undefined || touchAxis === 'vertical' || touchAxis === 'zoom')) {
      selectSlot(paintPosition(x));
      return;
    }
    if (!scrolling) {
      invalidateRest();
      scrolling = true;
      playback();
    }
    selectSlot(paintPosition(x));
    awaitNativeEnd();
  }
  // Do not cancel wheel/touch defaults: macOS supplies horizontal inertia and vertical
  // input continues to the page. A native gesture may interrupt an automatic transition.
  function interrupt() {
    lastHorizontalInput = performance.now();
    if (wantsPlay || motion) {
      wantsPlay = false;
      if (motion) {
        cancelMotion(true);
        gestureHandoff = scrolling = true;
      }
      playback();
    }
    guardEdges();
    if (guardPending) observeGuardRest();
    if (scrolling) awaitNativeEnd();
  }
  function gateHorizontalWheel(gated) {
    if (gated && savedOverflow === undefined) {
      savedOverflow = viewport.style.overflowX;
      savedOverscroll = viewport.style.overscrollBehaviorX;
      viewport.style.overflowX = 'hidden';
      viewport.style.overscrollBehaviorX = 'auto';
    } else if (!gated && savedOverflow !== undefined) {
      viewport.style.overflowX = savedOverflow;
      viewport.style.overscrollBehaviorX = savedOverscroll;
      savedOverflow = undefined;
    }
  }
  function resetWheel() {
    clearTimeout(wheelTimer);
    wheelTimer = 0;
    wheelAxis = '';
    wheelX = wheelY = 0;
    gateHorizontalWheel(false);
  }
  function expireWheel() {
    const remaining = WHEEL_IDLE_MS - (performance.now() - wheelAt);
    if (remaining > 0) wheelTimer = setTimeout(expireWheel,remaining);
    else resetWheel();
  }
  // Observe above the rail: the same vertical gesture can start on the page
  // and carry the gallery underneath a stationary pointer.
  on(document,'wheel',event => {
    if (event.ctrlKey || event.metaKey) { resetWheel(); return; }
    if (!event.deltaX && !event.deltaY) return;
    const now = performance.now();
    if (now - wheelAt >= WHEEL_IDLE_MS) resetWheel();
    wheelAt = now;
    if (!wheelTimer) wheelTimer = setTimeout(expireWheel,WHEEL_IDLE_MS);
    let dx = event.deltaX, dy = event.deltaY;
    if (event.shiftKey && !dx) { dx = dy; dy = 0; }
    const unit = event.deltaMode === 1 ? 16 : 1;
    wheelX += dx * (event.deltaMode === 2 ? innerWidth : unit);
    wheelY += Math.abs(dy) * (event.deltaMode === 2 ? innerHeight : unit);
    wheelAxis ||= gestureAxis(wheelX,wheelY);
    const onRail = viewport.contains(event.target);
    if (onRail) nativeTouch = false;
    // Keep the rail native while direction is undecided: hiding it on the first
    // tiny horizontal packet can latch a complete macOS gesture to its ancestor.
    gateHorizontalWheel(wheelAxis === 'vertical' && (onRail || visible));
    if (wheelAxis === 'horizontal' && onRail && dx) interrupt();
  },{capture:true,passive:true});
  on(viewport,'touchstart',event => {
    revision++;
    nativeTouch = true;
    resetWheel();
    touchAxis = event.touches.length === 1 ? '' : 'zoom';
    touchStart = event.touches[0];
    if (guardPending) clearTimeout(guardTimer);
  },{passive:true});
  function endTouch(event) {
    touchStart = event.touches[0];
    if (touchStart) return;
    touchAxis = '';
    if (guardPending) observeGuardRest();
    if (gestureHandoff) awaitNativeEnd();
    if (!scrolling && !motion && offsets.length) rebaseAtRest(paintPosition(viewport.scrollLeft));
  }
  on(viewport,'touchend',endTouch,{passive:true});
  on(viewport,'touchcancel',endTouch,{passive:true});
  on(viewport,'touchmove',event => {
    if (!touchStart || event.touches.length !== 1) return;
    const dx = event.touches[0].clientX - touchStart.clientX;
    const dy = event.touches[0].clientY - touchStart.clientY;
    touchAxis ||= gestureAxis(dx,dy);
    if (touchAxis === 'horizontal') interrupt();
  },{passive:true});
  on(viewport,'scroll',onScroll,{passive:true});
  on(viewport,'scrollend',finishNative);

  // Inactive cards are inert. A click on a visible peek (or its gap) therefore
  // hits the rail. Resolve it against the current physical card so a click can
  // also pick the displayed copy across either end of the logical sequence.
  function previewSlot(event) {
    if (accessibleSlot < 0 || slots[accessibleSlot].contains(event.target)) return -1;
    const bounds = slots[accessibleSlot].getBoundingClientRect();
    if (event.clientY < bounds.top || event.clientY > bounds.bottom) return -1;
    if (event.clientX < bounds.left) return Math.max(0,accessibleSlot - 1);
    if (event.clientX > bounds.right) return Math.min(slots.length - 1,accessibleSlot + 1);
    return -1;
  }
  let previewPress = null;
  on(viewport,'pointerdown',event => {
    previewPress = null;
    if (!event.isPrimary || event.button !== 0 || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
    const slot = previewSlot(event);
    if (slot !== -1) previewPress = {slot, x:event.clientX, y:event.clientY, moved:false};
  },{passive:true});
  on(viewport,'pointermove',event => {
    if (previewPress && Math.hypot(event.clientX-previewPress.x,event.clientY-previewPress.y)>8) previewPress.moved=true;
  },{passive:true});
  on(viewport,'pointercancel',() => { if (previewPress) previewPress.moved=true; });
  on(viewport,'click',event => {
    const press = previewPress;
    previewPress = null;
    if (!press || event.detail === 0 || event.button !== 0 || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
    event.preventDefault();
    event.stopPropagation();
    if (!press.moved && Math.hypot(event.clientX-press.x,event.clientY-press.y)<=8) {
      const slot = previewSlot(event);
      if (slot !== -1 && logical(slot) === logical(press.slot)) travel(slot,true);
      else goTo(logical(press.slot));
    }
  },{capture:true});

  function observeVisibility() {
    // A tall card can still play in a short landscape window.
    const threshold = .5 * Math.min(1, innerHeight / Math.max(1, viewport.clientHeight));
    if (threshold === viewThreshold) return;
    viewThreshold = threshold;
    observer?.disconnect();
    observer = new IntersectionObserver(([entry]) => {
      // Lazy copies can otherwise remain blank for a frame during a very fast sweep.
      // Start the shared responsive requests once on entry, as the gallery is reached.
      if (entry.isIntersecting && !warmed && !navigator.connection?.saveData) {
        warmed = true;
        for (const image of track.querySelectorAll('img[loading="lazy"]')) image.loading = 'eager';
      }
      // Enter once enough of the gallery can be seen. A small vertical adjustment
      // around that threshold shouldn't toggle a playing gallery on and off.
      visible = entry.isIntersecting && entry.intersectionRatio > 0 && (visible || entry.intersectionRatio >= threshold);
      host.dataset.galleryVisible = String(visible);
      playback();
    }, {threshold:[0,threshold]});
    observer.observe(viewport);
  }
  function alignCyclePixels(leftOf) {
    // WebKit can round scrollLeft to a CSS pixel even for fractional-width cards.
    // Absorb at most half a pixel in the join gap so the same artwork lands on
    // the same pixel grid after a complete cycle. Only decorative copies change.
    const first = slides[0], tailCopy = leading.at(-1);
    const tailMargin = parseFloat(getComputedStyle(slides.at(-1)).marginInlineEnd) || 0;
    const applied = (parseFloat(getComputedStyle(tailCopy).marginInlineEnd) || 0) - tailMargin;
    const cycle = leftOf(first) - leftOf(leading[0]) - applied;
    const correction = Math.round(cycle) - cycle;
    tailCopy.style.marginInlineEnd = tailMargin + correction + 'px';
    const headMargin = parseFloat(getComputedStyle(first).marginInlineStart) || 0;
    trailing[0].style.marginInlineStart = headMargin + correction + 'px';
  }
  function measure() {
    if (destroyed) return;
    observeVisibility();
    const width = viewport.clientWidth;
    const gap = parseFloat(getComputedStyle(track).columnGap) || 0;
    const alignStart = getComputedStyle(slides[0]).scrollSnapAlign.includes('start');
    const padding = getComputedStyle(viewport).scrollPaddingLeft;
    const startInset = (parseFloat(padding) || 0) * (padding.endsWith('%') ? width / 100 : 1);
    const inset = cardWidth => alignStart ? startInset : (width - cardWidth) / 2;
    const first = slots[0], last = slots.at(-1);
    const firstWidth = first.getBoundingClientRect().width, lastWidth = last.getBoundingClientRect().width;
    start.style.flexBasis = Math.max(0, inset(firstWidth) - gap) + 'px';
    end.style.flexBasis = Math.max(0, width - inset(lastWidth) - lastWidth - gap) + 'px';
    const translation = motion ? motion.from - travelPosition() : 0;
    const leftOf = (item, rect = item.getBoundingClientRect()) => rect.left - (motion?.animations.has(item) ? translation : 0);
    alignCyclePixels(leftOf);
    const viewportLeft = viewport.getBoundingClientRect().left + viewport.clientLeft - viewport.scrollLeft;
    const previous = offsets;
    bounds = slots.map(item => {
      const rect = item.getBoundingClientRect();
      const left = leftOf(item,rect) - viewportLeft;
      return {left,right:left + rect.width};
    });
    offsets = bounds.map(({left,right}) => left - inset(right - left));
    if (previous.length !== offsets.length || offsets.some((v,i) => Math.abs(v - previous[i]) > .25)) {
      if (scrolling || touchStart) selectSlot(paintPosition(motion ? travelPosition() : viewport.scrollLeft));
      else placeOriginal(motion?.slot ?? count + index);
    }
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
  on(document,'visibilitychange',() => { playback(); if (guardPending) observeGuardRest(); });
  on(window,'blur',() => { foreground = false; playback(); });
  on(window,'focus',() => { foreground = true; playback(); });
  on(window,'resize',measure);
  on(reduced,'change',() => {
    if (reduced.matches) wantsPlay = false;
    placeOriginal(motion?.slot ?? count + index);
  });

  slides.forEach((slide, i) => {
    const dot = dots[i];
    if (!dot || !host.id) return;
    slide.id ||= host.id + '-panel-' + (i + 1);
    dot.id ||= host.id + '-tab-' + (i + 1);
    slide.setAttribute('role','tabpanel');
    slide.setAttribute('aria-labelledby',dot.id);
    dot.setAttribute('aria-controls',slide.id);
    for (const [cycle, copy] of [leading[i], trailing[i]].entries()) {
      copy.id = host.id + '-runway-' + cycle + '-' + (i + 1);
      copy.setAttribute('role','tabpanel');
      copy.setAttribute('aria-labelledby',dot.id);
    }
  });

  select(index);
  measure();
  const resize = new ResizeObserver(measure);
  resize.observe(viewport);
  resize.observe(slides[0]);
  return () => {
    const saved = {index:motion ? logical(motion.slot) : index, elapsed:motion ? 0 : clock.currentTime, wantsPlay};
    destroyed = true;
    resetWheel();
    clearGuard();
    clock.cancel();
    fillWindow.remove();
    cancelMotion();
    clearTimeout(settleTimer);
    listeners.abort();
    resize.disconnect();
    observer.disconnect();
    enableSnap();
    for (const element of [start, ...leading, ...trailing, end]) element.remove();
    for (const slide of slides) {
      slide.inert = false;
      slide.removeAttribute('aria-hidden');
      const title = slide.querySelector('.gallery-title');
      title?.style.removeProperty('--gallery-distance');
      title?.style.removeProperty('--gallery-weight');
    }
    for (const dot of dots) {
      const slide = slides[Number(dot.dataset.galleryIndex)];
      if (slide?.id) dot.setAttribute('aria-controls',slide.id);
      dot.removeAttribute('data-gallery-morph');
      dot.style.removeProperty('--gallery-weight');
      dot.style.removeProperty('--gallery-shift');
    }
    track.removeAttribute('aria-live');
    delete host.dataset.playing;
    delete host.dataset.galleryActive;
    delete host.dataset.galleryVisible;
    delete host.dataset.galleryMoving;
    return saved;
  };
}
