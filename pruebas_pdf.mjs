// Comprueba el fichero que escribe web/pdf.js. No usa red ni navegador. Uso: node pruebas_pdf.mjs
import {Pdf, medir} from './web/pdf.js';
import './web/informe.js';   // que al menos se pueda cargar
let fallos = 0;
const ok = (n, bien) => { console.log(bien ? 'OK   ' : 'FALLA', n); if (!bien) fallos++; };
const doc = new Pdf();
doc.nuevaPagina();
doc.texto('Población (IC95) 13,1 % ñ \\', 48, 60);
doc.enlace(48, 60, 100, 12, 'https://example.org/a(b)?c=é');
doc.foto(Uint8Array.of(255, 216, 255, 217), 1, 1, 0, 0, 10, 10);
doc.nuevaPagina();
doc.texto('Página 1 de 2', 48, 800, {pagina: doc.paginas[0]});
const bytes = doc.cerrar({titulo: 'Título — ATLAS', autor: 'GIE Labs', asunto: 'x'}), t = Buffer.from(bytes).toString('latin1');
ok('Cabecera y final', t.startsWith('%PDF-1.4') && t.endsWith('%%EOF\n'));
const tabla = Number(t.match(/startxref\n(\d+)/)[1]), sitios = [...t.slice(tabla).matchAll(/^(\d{10}) 00000 n $/gm)].map(m => Number(m[1]));
ok('Cada objeto está donde dice el índice', t.startsWith('xref', tabla) && sitios.length === 10 && sitios.every((s, i) => t.startsWith(`${i + 1} 0 obj\n`, s)));
ok('Longitud de cada bloque', [...t.matchAll(/\/Length (\d+)>>\nstream\n/g)].every(m => t.startsWith('\nendstream', m.index + m[0].length + Number(m[1]))));
ok('Tildes, paréntesis y barras', t.includes('(Poblaci\xf3n \\(IC95\\) 13,1 % \xf1 \\\\) Tj'));
ok('Dos páginas y el pie añadido a la primera', t.includes('/Count 2') && doc.paginas[0].orden.at(-1).includes('1 de 2'));
ok('Enlace con caracteres especiales', t.includes('/URI(https://example.org/a\\(b\\)?c=%C3%A9)'));
ok('Medidas de Helvetica', medir('A', 1000) === 667 && medir('a', 1000) === 556 && medir('ñ', 1000) === 556 && medir(' ', 1000) === 278 && medir('A', 1000, true) === 722);
console.log(fallos ? `FALLAN ${fallos}` : 'TODO OK: 0 fallos');
process.exit(fallos ? 1 : 0);
