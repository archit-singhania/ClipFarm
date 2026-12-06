import {build} from 'esbuild';
import {readFile, writeFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import {dirname, resolve} from 'node:path';
import {gzipSync} from 'node:zlib';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
await build({entryPoints:[resolve(root,'web/ambient-scene.js')],outfile:resolve(root,'web/ambient.bundle.js'),
  bundle:true,minify:true,format:'esm',target:['es2020'],legalComments:'eof',sourcemap:false});
await writeFile(resolve(root,'web/THREE-LICENSE.txt'),await readFile(resolve(root,'node_modules/three/LICENSE')));
const output=await readFile(resolve(root,'web/ambient.bundle.js'));
const size=gzipSync(output).byteLength;
if(size>250*1024)throw new Error(`Ambient bundle exceeds250KiB gzip budget: ${size}`);
console.log(JSON.stringify({bundle:'web/ambient.bundle.js',bytes:output.byteLength,gzip_bytes:size}));
