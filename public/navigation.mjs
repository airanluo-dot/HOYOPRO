const compact = matchMedia('(max-width:833px)');
const reduced = matchMedia('(prefers-reduced-motion:reduce)');
const finePointer = matchMedia('(hover:hover) and (pointer:fine)');
const header = document.querySelector('.global');
const nav = document.getElementById('global-nav');
const menu = document.getElementById('menu');
const flyout = document.getElementById('nav-flyout');
const inner = document.getElementById('nav-flyout-content');
const back = document.getElementById('nav-back');
const curtain = document.getElementById('nav-curtain');
const homeLink = header.querySelector('.home');
let models = [];
let signature = '';
let activeId = '';
let expanded = false;
let hoverTimer, motionTimer;
let guardFocus = false;

function create(tag, cls, label) {
  const el = document.createElement(tag);
  el.className = cls;
  if (label) el.textContent = label;
  return el;
}
function anchor(item, cls, index) {
  const el = create('a', cls, item.label);
  el.href = item.href;
  el.style.setProperty('--i', index);
  return el;
}
function cancelMotion() {
  clearTimeout(motionTimer);
  delete header.dataset.navMotion;
  flyout.querySelector('.nav-leaving-content')?.remove();
}
function transitionTo(direction) {
  cancelMotion();
  if (reduced.matches) return;
  header.dataset.navMotion = direction;
  motionTimer = setTimeout(cancelMotion, direction === 'swap' ? 150 : (direction === 'enter' ? 650 : 410));
}
function moveFocus(el) {
  if (!el) return;
  guardFocus = true;
  el.focus({preventScroll:true});
  guardFocus = false;
}
function setState() {
  const mobile = compact.matches;
  const panel = Boolean(activeId);
  const opened = mobile ? expanded : panel;
  header.classList.toggle('menu-open', mobile && expanded);
  header.classList.toggle('sub-open', panel);
  header.classList.toggle('nav-open', opened);
  curtain.classList.toggle('active', opened && !mobile);
  document.documentElement.classList.toggle('nav-locked', opened && mobile);
  nav.inert = models.length > 0 && mobile && (!expanded || panel);
  flyout.inert = !panel;
  back.inert = !mobile || !panel;
  homeLink.inert = mobile && expanded;
  menu.setAttribute('aria-expanded', String(mobile && expanded));
  menu.setAttribute('aria-label', mobile && expanded ? '关闭游戏菜单' : '游戏菜单');
  if (mobile && expanded) {
    header.setAttribute('role','dialog');
    header.setAttribute('aria-modal','true');
    header.setAttribute('aria-label','游戏导航');
  } else {
    header.removeAttribute('role');
    header.removeAttribute('aria-modal');
    header.removeAttribute('aria-label');
  }
  for (const row of nav.children) {
    const current = row.dataset.id === activeId;
    row.classList.toggle('active', current);
    row.querySelector('.nav-drill').setAttribute('aria-expanded', String(current));
  }
  for (const region of document.querySelectorAll('main, footer')) region.inert = mobile && expanded;
  const viewportHeight = window.visualViewport?.height || window.innerHeight;
  const height = opened ? (mobile ? Math.max(0,viewportHeight-header.offsetHeight) : inner.offsetHeight) : 0;
  if (opened) {
    const duration = Math.min(480, Math.max(240,(mobile ? viewportHeight : height)/2));
    header.style.setProperty('--flyout-rate', (reduced.matches ? 0 : duration) + 'ms');
  }
  header.style.setProperty('--flyout-height', height + 'px');
}
function reset(restoreFocus=false) {
  clearTimeout(hoverTimer);
  cancelMotion();
  const previous = compact.matches ? menu : nav.querySelector('.nav-row.active a');
  activeId = '';
  expanded = false;
  setState();
  if (restoreFocus) moveFocus(previous);
}
function showSections(id, focusFirst=false) {
  const game = models.find(g => g.id === id);
  if (!game || (compact.matches && !expanded)) return;
  clearTimeout(hoverTimer);
  if (activeId !== id) {
    const swap = !compact.matches && Boolean(activeId);
    transitionTo(compact.matches ? 'forward' : (swap ? 'swap' : 'enter'));
    if (swap && !reduced.matches) {
      const old = create('div','nav-leaving-content');
      old.inert = true;
      old.setAttribute('aria-hidden','true');
      old.append(...Array.from(inner.children, x => x.cloneNode(true)));
      flyout.append(old);
    }
    activeId = id;
    const group = create('div','flyout-primary');
    group.append(create('p','flyout-label','浏览'+game.name),
      anchor({label:game.name,href:game.href},'flyout-main-link',0));
    const links = create('div','flyout-sections');
    links.append(create('p','flyout-label','游戏分区'));
    links.style.setProperty('--group-count', game.sections.length);
    game.sections.forEach((entry,i) => links.append(anchor(entry,'flyout-link',i)));
    inner.replaceChildren(group,links);
    flyout.scrollTop = 0;
  }
  setState();
  if (focusFirst) moveFocus(inner.querySelector('a'));
}
function closeDrill() {
  const previous = nav.querySelector('.nav-row.active .nav-drill');
  transitionTo('back');
  activeId = '';
  setState();
  moveFocus(previous);
}
export function renderNavigation(games) {
  const next = JSON.stringify(games);
  if (signature === next) return;
  models = games;
  signature = next;
  const prior = activeId;
  nav.replaceChildren(...games.map((g,i) => {
    const row = create('div','nav-row');
    row.dataset.id = g.id;
    row.style.setProperty('--i',i);
    const link = anchor({label:g.name,href:g.href},'global-link',i);
    if (g.selected) link.setAttribute('aria-current','page');
    link.setAttribute('aria-controls','nav-flyout');
    const drill = create('button','nav-drill');
    drill.type = 'button';
    drill.setAttribute('aria-label','浏览'+g.name+'分区');
    drill.setAttribute('aria-controls','nav-flyout');
    drill.innerHTML = '<svg width="14" height="20" viewBox="0 0 14 20" aria-hidden="true"><path d="m4 4 6 6-6 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
    row.append(link,drill);
    return row;
  }));
  nav.style.setProperty('--items',games.length);
  activeId = '';
  if (prior && models.some(g => g.id === prior)) showSections(prior); else setState();
}
menu.addEventListener('click',() => {
  if (expanded) { reset(true); return; }
  cancelMotion();
  menu.classList.add('was-open');
  expanded = true;
  activeId = '';
  nav.scrollTop = 0;
  setState();
  moveFocus(nav.querySelector('.global-link'));
});
back.addEventListener('click',closeDrill);
nav.addEventListener('pointerover',e => {
  if (compact.matches || !finePointer.matches || e.pointerType === 'touch') return;
  const row = e.target.closest('.nav-row');
  if (!row || row.contains(e.relatedTarget)) return;
  clearTimeout(hoverTimer);
  hoverTimer = setTimeout(() => showSections(row.dataset.id),120);
});
nav.addEventListener('focusin',e => {
  if (!compact.matches && !guardFocus && e.target.matches('a:focus-visible')) showSections(e.target.closest('.nav-row').dataset.id);
});
header.addEventListener('click',e => {
  const drill = e.target.closest('.nav-drill');
  if (drill) showSections(drill.parentElement.dataset.id,true);
  else if (e.target.closest('a[href]') && (expanded || activeId) && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey) reset();
});
header.addEventListener('pointerleave',e => {
  if (compact.matches || e.pointerType === 'touch') return;
  clearTimeout(hoverTimer);
  if (!inner.contains(document.activeElement)) reset();
});
homeLink.addEventListener('pointerenter',() => { if (!compact.matches) reset(); });
curtain.addEventListener('click',() => reset());
document.addEventListener('focusin',e => { if (!compact.matches && activeId && !header.contains(e.target)) reset(); });
header.addEventListener('keydown',e => {
  if (e.key === 'ArrowDown' && e.target.matches('.global-link')) {
    e.preventDefault();
    showSections(e.target.parentElement.dataset.id,true);
  }
});
document.addEventListener('keydown',e => {
  if (!(activeId || expanded)) return;
  if (e.key === 'Escape') {
    e.preventDefault();
    reset(true);
    return;
  }
  if (e.key !== 'Tab' || !compact.matches || !expanded) return;
  const stops = [...header.querySelectorAll('a[href],button')].filter(el =>
    !el.closest('[inert]') && el.offsetWidth > 0 && getComputedStyle(el).visibility !== 'hidden');
  const first = stops[0], last = stops.at(-1);
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); moveFocus(last); }
  if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); moveFocus(first); }
});
compact.addEventListener('change',() => reset());
reduced.addEventListener('change',() => { cancelMotion(); setState(); });
const measure = () => { if (expanded || activeId) setState(); };
window.addEventListener('resize',measure);
window.visualViewport?.addEventListener('resize',measure);
window.addEventListener('pagehide',() => reset());
setState();
