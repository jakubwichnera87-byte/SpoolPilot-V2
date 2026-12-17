import {build} from 'esbuild'
import {readFileSync} from 'node:fs'
const license=path=>readFileSync(path,'utf8')
await build({entryPoints:['entry.js'],bundle:true,minify:true,format:'esm',
  banner:{js:'/*!\n'+license('mit.txt')+'\njsQR 1.4.0\n'+license('node_modules/jsqr/LICENSE')+'\n*/'},
  outfile:'../../web/qr.mjs'})
