# Brisa

Limpiador de archivos basura para Windows: gratis, sin publicidad y sin telemetría.

![Limpieza](docs/limpieza.png)

## Funciones

**Limpieza**
- Archivos temporales, cachés de navegadores (Chrome, Edge, Brave, Opera, Firefox), Papelera, restos de Windows Update, miniaturas e informes de errores.
- Descargas de más de 90 días, que van a la Papelera en lugar de borrarse.
- Vista previa de cada categoría antes de borrar y confirmación antes de limpiar.
- Punto de restauración automático si se ejecuta como administrador.

**Desinstalar programas**
- Lista de todo lo instalado, con búsqueda, tamaño y fecha.
- Abre el desinstalador oficial de cada programa.
- Después busca las carpetas que quedaron y las manda a la Papelera.

**Discos**
- Una tarjeta por unidad con espacio libre, tipo (SSD o HDD) y estado de salud que informa Windows.
- Analiza una unidad y muestra las carpetas y los archivos que más ocupan.
- Permite abrir su ubicación o mandarlos a la Papelera.

**Otros**
- Programas que arrancan con Windows (solo consulta).
- Historial de limpiezas.

| Desinstalar | Discos |
|---|---|
| ![Desinstalar](docs/desinstalar.png) | ![Discos](docs/discos.png) |

## Descargar

Bajá `Brisa.exe` desde la sección **Releases** del repositorio. No necesita instalación.

> Windows SmartScreen puede advertir que la app no es conocida porque el `.exe` no está firmado digitalmente. Tocá "Más información" → "Ejecutar de todas formas".

## Ejecutar desde el código

Requiere Python 3.10 o más nuevo.

```
pip install -r requirements.txt
python main.py
```

Para compilar el `.exe` en tu PC: `compilar.bat` (queda en `dist\Brisa.exe`).

## Compilación automática (GitHub Actions)

El workflow `.github/workflows/compilar.yml` corre en Windows y:

1. Revisa el código con ruff.
2. Abre la app en modo de prueba (`--smoke-test`) para confirmar que arranca.
3. Compila `Brisa.exe` con PyInstaller y lo vuelve a probar.
4. Lo guarda como artefacto descargable en la pestaña **Actions**.
5. Si subís una etiqueta que empieza con `v`, crea una **Release** con el `.exe` adjunto:

```
git tag v0.2.0
git push origin v0.2.0
```

## Estructura

```
main.py               punto de entrada
brisa/
  app.py              arranque y prueba de humo
  base.py             colores, estilos y utilidades
  limpieza.py         análisis y borrado de archivos basura
  programas.py        programas instalados y desinstalador
  discos.py           unidades, salud y análisis de espacio
  widgets.py          componentes de la interfaz
  ventana.py          ventana principal y navegación
assets/               ícono
```

## Seguridad

- No entra en accesos directos ni uniones de carpetas.
- Saltea los archivos en uso.
- Nunca toca la carpeta Windows desde el análisis de discos.
- Lo que no es caché o temporal (descargas, restos de programas, archivos del analizador) va a la Papelera y se puede recuperar.
