"""Lanza a la vez todas las comprobaciones y termina con código 1 si alguna falla. No usa ningún LLM.
Uso: python pruebas_todas.py"""
import subprocess, sys

sys.stdout.reconfigure(encoding="utf-8")
PRUEBAS = [[sys.executable, f] for f in ("pruebas.py", "pruebas_servidor.py", "pruebas_datos.py", "pruebas_sitio.py")] + [
    ["node", f] for f in ("chat/pruebas_limites.mjs", "chat/pruebas_contenedor.mjs", "pruebas_ahora.mjs", "pruebas_pdf.mjs")]
procesos = [(p[1], subprocess.Popen(p, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")) for p in PRUEBAS]
mal = 0
for nombre, p in procesos:
    salida = p.communicate()[0]
    mal += p.returncode != 0
    print(f"{'OK   ' if p.returncode == 0 else 'FALLA'} {nombre}: {salida.strip().splitlines()[-1] if salida.strip() else 'sin salida'}")
    if p.returncode:
        print(salida)
print("\nTODO OK" if not mal else f"\nFALLAN {mal} de {len(PRUEBAS)}")
sys.exit(1 if mal else 0)
