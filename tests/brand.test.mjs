import {createHash} from 'node:crypto';
import {readFile, readdir} from 'node:fs/promises';
import assert from 'node:assert/strict';
import test from 'node:test';

const root = new URL('../public/',import.meta.url);
const supplied = {
  "hoyopro-wordmark-original.svg": "6e32e9061c07c6d21d1e71d977859a1ae1ef1fa854b36df04cc6f916e0f6f3fe",
  "hoyopro-emblem-original.svg": "eb1399617d1949a6df3bf17ddb6a9513f6756081ddf919eb78fa3cd17e01fb9b",
  "favicon.svg": "65a254948f365681156554f0c85c4fb2983977399b3bd797406ac82a368656a1",
  "favicon.ico": "f71422306ba81562e3692045ae80314eaaef95e4e19e379210721e769dd4ec0f",
  "apple-touch-icon.png": "c346529946ef44d09024a43b1a8ee874bd69fb156e0d375ac0c6eb8954b73e74",
  "safari-pinned-tab.svg": "1a71f4f72fa3dcddfb15f090afafe99db96e69d777c16184420319361638c96c"
};

test('primary brand artwork and browser icons match the supplied originals', async () => {
  for (const [name,digest] of Object.entries(supplied)) {
    const bytes = await readFile(new URL('brand/'+name,root));
    assert.equal(createHash('sha256').update(bytes).digest('hex'),digest,name);
  }
});

test('website and installable icon paths resolve inside a GitHub Pages project', async () => {
  const html = await readFile(new URL('index.html',root),'utf8');
  const urls = [...html.matchAll(/(?:href|src|srcset)="(\.\/brand\/[^"]+)"/g)].map(match=>match[1]);
  assert.ok(urls.includes('./brand/tab-ring-v2/ink.svg'));
  assert.ok(urls.includes('./brand/site.webmanifest'));
  for (const url of urls) assert.ok((await readFile(new URL(url,root))).length);
  const manifest=JSON.parse(await readFile(new URL('brand/site.webmanifest',root),'utf8'));
  assert.equal(manifest.name,'HOYOPRO');
  const publicURL=new URL('https://example.org/HOYOPRO/brand/site.webmanifest');
  for (const field of ['scope','start_url','id']) assert.equal(new URL(manifest[field],publicURL).pathname,'/HOYOPRO/');
  for (const icon of manifest.icons) {
    assert.ok((await readFile(new URL('brand/'+icon.src,root))).length);
    if(icon.purpose==='any')assert.equal(icon.src,'tab-ring-v2/ring-'+icon.sizes.split('x')[0]+'.png');
    if(icon.purpose==='maskable')assert.match(icon.src,/^pwa-maskable-/);
  }
});

test('each static document declares HOYOPRO and the transparent tab artwork', async () => {
  const games=await readdir(new URL('games/',root),{withFileTypes:true});
  const pages=['index.html','404.html',...games.filter(item=>item.isDirectory()).map(item=>'games/'+item.name+'/index.html')];
  for (const page of pages) {
    const html=await readFile(new URL(page,root),'utf8');
    const head=html.slice(0,html.indexOf('</head>'));
    assert.match(head,/<title>HOYOPRO<\/title>/,page);
    const links=[...head.matchAll(/<link\b[^>]*>/g)].map(m=>Object.fromEntries(
      [...m[0].matchAll(/([a-z-]+)="([^"]*)"/g)].map(a=>[a[1],a[2]])));
    const icons=links.filter(link=>link.rel==='icon');
    assert.ok(icons.length,page);
    for(const icon of icons) assert.match(icon.href,/brand\/tab-ring-v2\//,page);
    for(const [file,scheme] of [['ink.svg','light'],['white.svg','dark'],['ink-32.png','light'],['white-32.png','dark']]) {
      const entry=icons.find(link=>link.href.endsWith('/'+file));
      assert.ok(entry,page+' '+file);
      if (scheme==='dark' || entry.media) assert.match(entry.media,new RegExp('prefers-color-scheme:\\s*'+scheme),page+' '+file);
    }
    assert.ok(icons.some(link=>link.href.endsWith('/ring.ico')),page);
    assert.ok(icons.some(link=>link.href.endsWith('/white.ico') && /prefers-color-scheme:\s*dark/.test(link.media)),page);
    const touch=links.filter(link=>link.rel==='apple-touch-icon');
    for(const link of touch)assert.ok(link.href.endsWith('/tab-ring-v2/ring-'+link.sizes.split('x')[0]+'.png'),page);
    if(page!=='404.html')assert.ok(touch.some(link=>link.sizes==='180x180'),page);
  }
});

test('each game detail page displays a local path-based SVG title before hydration', async () => {
  const games = JSON.parse(await readFile(new URL('../config/games.json',root),'utf8'));
  for (const {id} of games) {
    const file = id + '.svg';
    const svg = await readFile(new URL('wordmarks/'+file,root),'utf8');
    assert.match(svg,/<svg\b[^>]*\bviewBox="/,file);
    assert.match(svg,/<path\b/,file);
    assert.doesNotMatch(svg,/<(?:image|foreignObject)\b|data:image\//i,file);
    const page = await readFile(new URL('games/'+id+'/index.html',root),'utf8');
    assert.ok(page.includes('class="game-wordmark" src="./wordmarks/'+file+'"'),id);
  }
});
