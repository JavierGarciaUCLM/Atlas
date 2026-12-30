// Ejecuta calcularTramos (web/calculo.js) con los filtros que le pasa pruebas.py y devuelve el resultado en JSON.
import {readFileSync} from 'node:fs';
import {calcularTramos, accidentesPorMunicipio} from './web/calculo.js';

const D = JSON.parse(readFileSync(process.argv[3], 'utf8'));
const casos = JSON.parse(readFileSync(process.argv[2], 'utf8'));
console.log(JSON.stringify({
  casos: casos.map(f => calcularTramos(D, f)),
  municipios: accidentesPorMunicipio(D),
}));
