import {createHash} from 'node:crypto';
import {readFile} from 'node:fs/promises';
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
  assert.ok(urls.includes('./brand/favicon.svg'));
  assert.ok(urls.includes('./brand/site.webmanifest'));
  for (const url of urls) assert.ok((await readFile(new URL(url,root))).length);
  const manifest=JSON.parse(await readFile(new URL('brand/site.webmanifest',root),'utf8'));
  assert.equal(manifest.name,'HOYOPRO');
  const publicURL=new URL('https://example.org/HOYOPRO/brand/site.webmanifest');
  for (const field of ['scope','start_url','id']) assert.equal(new URL(manifest[field],publicURL).pathname,'/HOYOPRO/');
  for (const icon of manifest.icons) assert.ok((await readFile(new URL('brand/'+icon.src,root))).length);
});
