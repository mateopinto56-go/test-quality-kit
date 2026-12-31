[English](README.md) | Español

# test-quality-kit

Cuatro herramientas pequeñas y sin dependencias (biblioteca estándar de Python). Comprueban si tus pruebas detectan un fallo, corren solo las pruebas a las que afecta un cambio, ponen tope a la memoria de un comando y guardan las tareas que un proceso no pudo cerrar.

| Herramienta | Qué hace |
| --- | --- |
| `bin/mutate-check` | Pruebas de mutación para cualquier comando de pruebas: aplica cada cambio listado a una **copia** del proyecto y exige que las pruebas fallen. Un mutante que sobrevive indica que las pruebas no protegen esa regla. |
| `bin/affected-tests` | Elige solo los archivos de prueba de Python que dependen de lo que cambió (grafo estático de imports, `--since REF_GIT`) y puede ejecutarlos. |
| `bin/tree-bounded-run` | Ejecuta un comando con tope de memoria sobre **todo su árbol de procesos**, límite de tiempo y salida acotada; la salida completa va a un registro. |
| `bin/impossible-log` | Registro solo-añadir de tareas que un proceso no pudo cerrar (encargo literal, commit de partida, comprobación fallida y los últimos 4000 caracteres de su salida) con limpieza de secretos, para repetirlas con un modelo o herramienta mejor. |
| [`tools/leaky-tests`](tools/leaky-tests) (en inglés) | Para paquetes de [Blood](https://github.com/anomalyco/blood): dice qué prueba dejó un proceso encendido. Escrita en Blood, se compila aparte de las cuatro de Python. |
| [`tools/lint-allow`](tools/lint-allow) (en inglés) | Para paquetes de [Blood](https://github.com/anomalyco/blood): permite un aviso de `blood lint` en un solo sitio y con su motivo, y avisa de los permisos que ya no tapan nada. Escrita en Blood. |

> **`tree-bounded-run` puede vaciar un archivo que tu comando lee.** Actualiza si usas de la v0.1.0 a la v0.3.0. Las versiones nuevas aún lo vacían si solo se nombra dentro de `sh -c '…'`, de un guion, de `@archivo` o de una carpeta: pon en `--log` un archivo nuevo. Mira [el archivo que puedes perder](#el-archivo-que-puedes-perder).

## Pruébalo con una sola orden

```sh
uv run -q --script https://raw.githubusercontent.com/mateopinto56-go/test-quality-kit/v0.4.0/bin/tree-bounded-run --max-mem-mb 100 -- python3 -c 'import time; x = bytearray(3 * 10**8); time.sleep(9)'
```

La orden de Python pide unos 300 MB; `tree-bounded-run` la detiene por pasar del tope de 100 MB y sale con 125. Necesitas [uv](https://docs.astral.sh/uv/); no hay que clonar nada.

![Terminal: tree-bounded-run detiene una orden que pasa de 100 MB: exit=125 peak=299MB](docs/demo.gif)

## Instalación

```sh
git clone https://github.com/mateopinto56-go/test-quality-kit.git && cd test-quality-kit && chmod +x bin/*
export PATH="$PWD/bin:$PATH"
```

Python 3.8+ y git. macOS o Linux (`tree-bounded-run` lee `ps`).

## Ejemplos

La primera orden sale con 1 a propósito: el mutante `adult-boundary` sobrevive porque las pruebas del ejemplo nunca comprueban los 18 años. `npm test` representa tu propia orden de pruebas.

```sh
mutate-check examples/mutants.example.json
affected-tests --since origin/main
affected-tests --since origin/main --run -- python3 -m pytest -q
tree-bounded-run --max-mem-mb 2048 --timeout 600 -- npm test
impossible-log add --task "Flaky upload test" --prompt "Make it deterministic" --check "pytest -q" --output "1 failed"
impossible-log rerun 1 --model model-x --result "passes now"
```

Sin `--run`, `affected-tests` solo lista los archivos de prueba afectados. Los códigos de salida están en el `--help` de cada herramienta (`tree-bounded-run`: 124 límite de tiempo, 125 tope de memoria, 128 más el número de la señal si lo paras con SIGTERM o SIGHUP, que también termina el comando; `mutate-check`: 1 sobrevivientes, 2 error de configuración).

## En GitHub Actions

Copia esto en `.github/workflows/mutants.yml`:

```yaml
name: mutants
on: pull_request
permissions:
  contents: read
jobs:
  mutants:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: mateopinto56-go/test-quality-kit@v0.4.0
```

y di en `mutants.json`, en la raíz de tu repositorio, cómo se corren tus pruebas y qué hay que romper:

```json
{
  "command": "python3 -m unittest discover -s tests",
  "mutants": [
    {"name": "adult-boundary", "file": "src/calc.py", "find": ">= 18", "replace": "> 18"}
  ]
}
```

La comprobación falla si tus pruebas siguen pasando al cambiar `>= 18` por `> 18`: nadie comprueba los 18 años. La orden puede ser de cualquier lenguaje. Antes de usarlo:

- Las pruebas corren en copias de tu proyecto: una vez sin cambios, una por cada cambio y, si alguno se notó, otra vez sin cambios. Si fallan sin cambios, el código de salida es 2, así que tienen que poder repetirse en la misma máquina, también después de fallar.
- Las copias van sin `.git`, `node_modules`, `.venv` ni `venv`. Si tus pruebas necesitan algo de eso, créalo dentro de la orden: `npm ci && npm test`.
- Si tus pruebas necesitan paquetes, instálalos entre los dos `uses`, por ejemplo `- run: python3 -m pip install pytest`.
- No instales tu propio proyecto con `pip install`: las pruebas podrían leer el código original y no la copia cambiada. Usa `PYTHONPATH=src python3 -m pytest`.
- Cada pasada puede durar 120 segundos. Un cambio que pasa del límite cuenta como `KILLED`. Las pasadas sin cambios pueden construir todos los archivos que listas, no solo uno. Si tus pruebas o tu construcción tardan más, añade `"timeout": 600` a `mutants.json`.
- Para otro nombre de archivo, añade `with: {config: ci/mutants.json}`. Si está en una subcarpeta, como aquí, di en él dónde está la raíz del proyecto: `"cwd": ".."`.

## El archivo que puedes perder

- `tree-bounded-run` vacía el archivo de `--log` antes de arrancar tu comando, en todas las versiones. De la v0.1.0 a la v0.3.0 no comprueba si tu comando lo usa.
- Si tu comando lee ese mismo archivo, como en `tree-bounded-run --log datos.txt -- sort datos.txt`, pierdes lo que tenía.
- Desde la v0.4.0 sale con 2, sin arrancar nada, si ese archivo es el comando, uno de sus argumentos o su entrada estándar.
- No ve el que va dentro de `sh -c '…'`, de un guion, de `@archivo` o de una carpeta, y lo sigue vaciando: pon en `--log` un archivo nuevo.

## Límites

- `mutate-check` aplica exactamente los reemplazos de texto que listes; no genera mutantes por ti. Copia el proyecto, así que los árboles grandes son lentos. Las copias, también las de las pasadas sin cambios, van sin `.git`, `node_modules`, `.venv` ni `venv`: si tus pruebas necesitan algo de eso, créalo dentro de la orden, como en `npm ci && npm test`. Después de cada pasada termina lo que la orden dejó corriendo, pero no un proceso que se fue a su propia sesión (`setsid`).
- `affected-tests` usa un grafo **estático**, y cuenta lo que se carga antes de cada archivo de prueba: el `conftest.py` y el `__init__.py` de su carpeta y de las de encima, y los módulos de `pytest_plugins`, si están escritos como texto con `=` o `+=`; una variable, `.append` o `.extend` no se ven.
- Los `conftest.py` e `__init__.py` que quedan por encima de `--root` no se ven. Los imports dinámicos, los plugins y los archivos de datos son invisibles, así que mantén una ejecución completa en CI.
- Los cambios en `conftest.py`, `pyproject.toml`, `requirements*.txt` y similares seleccionan todas las pruebas: en cualquier parte del repositorio con `--since`, pero solo dentro de `--root` si nombras los archivos.
- `tree-bounded-run` mide la memoria cada `--poll` segundos y puede perder un pico más corto; la memoria residente cuenta las páginas compartidas una vez por proceso. No cuenta la memoria que el sistema ha comprimido (macOS lo hace con los procesos quietos) o pasado a swap, así que una orden puede usar más de `--max-mem-mb` sin que la corte.
- `impossible-log` limpia formas conocidas de secretos y rechaza las entradas que aún parecen uno, pero no puede garantizar que no quede texto sensible: revisa las entradas antes de compartirlas.
- Una contraseña hecha solo de palabras en minúscula que empieza por disk, task, risk, desk o mask, como `desk-lamp-orange-river`, queda a la vista salvo que algo en la misma línea, como mucho 200 caracteres antes, la señale como contraseña (`password`, `token`, `=`, `:`, `-p`, un usuario en una URL). La v0.1.0 la tapaba. Para taparla, escribe `password=` justo delante, o quítala.

## Pruebas

```sh
bash tests/run.sh
```

## Licencia

MIT, ver [LICENSE](LICENSE).

---

¿Lo quieres montado en tu equipo o negocio? → [Lo instalamos por ti](https://github.com/mateopinto56-go/agent-ops-toolkit/blob/main/docs/lo-instalamos.md?utm_source=github&utm_medium=readme&utm_campaign=test-quality-kit)
