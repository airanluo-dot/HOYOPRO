/** Render the shared tab strip and play/pause control into prerendered or live gallery markup. */
export function galleryControls(labels, tablistLabel = '选择轮播项目') {
  if (labels.length < 2) return '';
  const controls = document.createElement('div');
  controls.className = 'gallery-controls';
  const tabs = document.createElement('div');
  tabs.className = 'gallery-dots';
  tabs.setAttribute('role', 'tablist');
  tabs.setAttribute('aria-label', tablistLabel);
  labels.forEach((label, i) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.galleryIndex = String(i);
    button.setAttribute('role', 'tab');
    button.setAttribute('aria-label', label);
    button.setAttribute('aria-selected', String(i === 0));
    button.tabIndex = i === 0 ? 0 : -1;
    button.append(document.createElement('span'));
    tabs.append(button);
  });
  const play = document.createElement('button');
  play.type = 'button';
  play.dataset.galleryPlay = '';
  play.setAttribute('aria-label', '播放轮播');
  play.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path class="play-glyph" d="M6 4a1 1 0 0 1 1.5-.86l14 8a1 1 0 0 1 0 1.72l-14 8A1 1 0 0 1 6 20Z"/><g class="pause-glyph"><rect x="4" y="3" width="6" height="18" rx="1.5"/><rect x="14" y="3" width="6" height="18" rx="1.5"/></g></svg>';
  controls.append(tabs, play);
  const dock = document.createElement('div');
  dock.className = 'gallery-dock';
  dock.append(controls);
  return dock.outerHTML;
}
