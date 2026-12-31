// Escribe un PDF sencillo: texto con Helvetica, líneas, rectángulos, enlaces y fotos JPEG. No depende de la página.
// Las medidas van en puntos y la vertical se cuenta desde arriba.
export const ANCHO = 595, ALTO = 842;

// Ancho de cada carácter (códigos 32 a 255 de windows-1252), en milésimas del cuerpo de letra
const MEDIDAS = {
  normal: '278 278 355 556 556 889 667 191 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 556 556 556 278 278 584 584 584 556 1015 667 667 722 722 667 611 778 722 278 500 667 556 833 722 778 667 778 722 667 611 722 667 944 667 667 611 278 278 278 469 556 333 556 556 500 556 556 278 556 556 222 222 500 222 833 556 556 556 556 333 500 278 556 500 722 500 500 500 334 260 334 584 750 556 750 222 556 333 1000 556 556 333 1000 667 333 1000 750 611 750 750 222 222 333 333 350 556 1000 333 1000 500 333 944 750 500 667 278 333 556 556 556 556 260 556 333 737 370 556 584 333 737 552 400 549 333 333 333 576 537 333 333 333 365 556 834 834 834 611 667 667 667 667 667 667 1000 722 667 667 667 667 278 278 278 278 722 722 778 778 778 778 778 584 778 722 722 722 722 667 667 611 556 556 556 556 556 556 889 500 556 556 556 556 278 278 278 278 556 556 556 556 556 556 556 549 611 556 556 556 556 500 556 500',
  negrita: '278 333 474 556 556 889 722 238 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 556 556 556 333 333 584 584 584 611 975 722 722 722 722 667 611 778 722 278 556 722 611 833 722 778 667 778 722 667 611 722 667 944 667 667 611 333 278 333 584 556 333 556 611 556 611 556 333 611 611 278 278 556 278 889 611 611 611 611 389 556 333 611 556 778 556 556 500 389 280 389 584 750 556 750 278 556 500 1000 556 556 333 1000 667 333 1000 750 611 750 750 278 278 500 500 350 556 1000 333 1000 556 333 944 750 500 667 278 333 556 556 556 556 280 556 333 737 370 556 584 333 737 552 400 549 333 333 333 576 556 333 333 333 365 556 834 834 834 611 722 722 722 722 722 722 1000 722 667 667 667 667 278 278 278 278 722 722 778 778 778 778 778 584 778 722 722 722 722 667 667 611 556 556 556 556 556 556 889 556 556 556 556 556 278 278 278 278 611 611 611 611 611 611 611 549 611 611 611 611 611 556 611 556',
};
for (const k in MEDIDAS) MEDIDAS[k] = MEDIDAS[k].split(' ').map(Number);
const CODIGOS = new Map([...new TextDecoder('windows-1252').decode(Uint8Array.from({length: 256}, (_, i) => i))].map((c, i) => [c, i]));
const codigos = t => [...t].map(c => CODIGOS.get(c) ?? 63);
const n = v => String(Math.round(v * 100) / 100);
const tinta = c => [1, 3, 5].map(i => n(parseInt(c.slice(i, i + 2), 16) / 255)).join(' ');
const literal = t => '(' + String.fromCharCode(...codigos(t)).replace(/[\\()]/g, '\\$&') + ')';
const unicode = t => '<FEFF' + Array.from({length: t.length}, (_, i) => t.charCodeAt(i).toString(16).padStart(4, '0')).join('') + '>';

export const medir = (t, cuerpo, negrita) => codigos(t).reduce((s, c) => s + (MEDIDAS[negrita ? 'negrita' : 'normal'][c - 32] || 0), 0) * cuerpo / 1000;

export class Pdf {
  paginas = [];
  fotos = [];

  nuevaPagina() { this.paginas.push({orden: [], enlaces: []}); }
  // Las páginas ya escritas se pueden completar después (pie con el total de páginas)
  poner(orden, pagina = this.paginas.at(-1)) { pagina.orden.push(orden); }

  texto(t, x, y, {cuerpo = 9.5, negrita = false, color = '#131211', a = 'izquierda', pagina} = {}) {
    if (a === 'derecha') x -= medir(t, cuerpo, negrita);
    if (a === 'centro') x -= medir(t, cuerpo, negrita) / 2;
    this.poner(`BT /${negrita ? 'B' : 'N'} ${n(cuerpo)} Tf ${tinta(color)} rg ${n(x)} ${n(ALTO - y)} Td ${literal(t)} Tj ET`, pagina);
  }
  caja(x, y, ancho, alto, color) { this.poner(`${tinta(color)} rg ${n(x)} ${n(ALTO - y - alto)} ${n(ancho)} ${n(alto)} re f`); }
  linea(x1, y1, x2, y2, color = '#131211', grosor = .5, pagina) {
    this.poner(`${tinta(color)} RG ${n(grosor)} w ${n(x1)} ${n(ALTO - y1)} m ${n(x2)} ${n(ALTO - y2)} l S`, pagina);
  }
  enlace(x, y, ancho, alto, destino) {
    this.paginas.at(-1).enlaces.push(`<</Type/Annot/Subtype/Link/Border[0 0 0]/Rect[${[x, ALTO - y - alto, x + ancho, ALTO - y].map(n).join(' ')}]/A<</S/URI/URI${literal(encodeURI(decodeURI(destino)))}>>>>`);
  }
  foto(jpeg, px, py, x, y, ancho, alto) {
    this.fotos.push({jpeg, px, py});
    this.poner(`q ${n(ancho)} 0 0 ${n(alto)} ${n(x)} ${n(ALTO - y - alto)} cm /F${this.fotos.length} Do Q`);
  }

  // Devuelve los bytes del fichero
  cerrar({titulo, autor, asunto}) {
    const objetos = [], nuevo = (dic, datos) => objetos.push([dic, datos]);
    const flujo = t => Uint8Array.from(t, c => c.charCodeAt(0));
    const primera = 6 + this.fotos.length;   // 1 catálogo, 2 páginas, 3-4 letras, 5 información, fotos, y dos objetos por página
    nuevo(`<</Type/Catalog/Pages 2 0 R/Lang(es)/ViewerPreferences<</DisplayDocTitle true>>>>`);
    nuevo(`<</Type/Pages/Count ${this.paginas.length}/Kids[${this.paginas.map((_, i) => `${primera + 2 * i} 0 R`).join(' ')}]>>`);
    for (const letra of ['Helvetica', 'Helvetica-Bold']) nuevo(`<</Type/Font/Subtype/Type1/BaseFont/${letra}/Encoding/WinAnsiEncoding>>`);
    nuevo(`<</Title${unicode(titulo)}/Author${unicode(autor)}/Subject${unicode(asunto)}>>`);
    for (const {jpeg, px, py} of this.fotos) nuevo(`<</Type/XObject/Subtype/Image/Width ${px}/Height ${py}/ColorSpace/DeviceRGB/BitsPerComponent 8/Filter/DCTDecode/Length ${jpeg.length}>>`, jpeg);
    const fotos = this.fotos.map((_, i) => `/F${i + 1} ${6 + i} 0 R`).join('');
    this.paginas.forEach(({orden, enlaces}, i) => {
      nuevo(`<</Type/Page/Parent 2 0 R/MediaBox[0 0 ${ANCHO} ${ALTO}]/Contents ${primera + 2 * i + 1} 0 R/Resources<</Font<</N 3 0 R/B 4 0 R>>/XObject<<${fotos}>>>>/Annots[${enlaces.join('')}]>>`);
      const datos = flujo(orden.join('\n'));
      nuevo(`<</Length ${datos.length}>>`, datos);
    });
    const partes = [], sitios = [];
    let largo = 0;
    const escribir = b => { partes.push(b); largo += b.length; };
    escribir(flujo('%PDF-1.4\n%\xe2\xe3\xcf\xd3\n'));
    objetos.forEach(([dic, datos], i) => {
      sitios.push(largo);
      escribir(flujo(`${i + 1} 0 obj\n${dic}\n`));
      if (datos) { escribir(flujo('stream\n')); escribir(datos); escribir(flujo('\nendstream\n')); }
      escribir(flujo('endobj\n'));
    });
    const tabla = largo;
    escribir(flujo(`xref\n0 ${objetos.length + 1}\n0000000000 65535 f \n${sitios.map(s => String(s).padStart(10, '0') + ' 00000 n \n').join('')}`
      + `trailer\n<</Size ${objetos.length + 1}/Root 1 0 R/Info 5 0 R>>\nstartxref\n${tabla}\n%%EOF\n`));
    const todo = new Uint8Array(largo);
    let i = 0;
    for (const b of partes) { todo.set(b, i); i += b.length; }
    return todo;
  }
}
