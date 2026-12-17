# Brisa: limpiador de Windows

## Cómo probarlo
1. Instalá Python 3.10 o más nuevo desde python.org (marcá "Add Python to PATH").
2. Poné `brisa.py`, `requirements.txt` y `compilar.bat` en una misma carpeta.
3. Abrí una terminal en esa carpeta y ejecutá:
   ```
   pip install -r requirements.txt
   python brisa.py
   ```

## Cómo crear el .exe
Hacé doble clic en `compilar.bat`. El programa queda en `dist\Brisa.exe`.

## Qué limpia
| Categoría | Qué hace |
|---|---|
| Archivos temporales | Borra los archivos de más de 24 h de la carpeta TEMP (y de C:\Windows\Temp si es administrador) |
| Caché de navegadores | Chrome, Edge, Brave, Opera y Firefox. Saltea el navegador que esté abierto |
| Papelera de reciclaje | La vacía |
| Restos de Windows Update | Paquetes descargados hace más de 10 días (requiere administrador) |
| Miniaturas e informes de errores | Caché de miniaturas e informes de errores de Windows |
| Descargas de más de 90 días | Las manda a la Papelera, no las borra. Viene desmarcada |

## Seguridad
- Antes de borrar muestra qué se va a limpiar y pide confirmación.
- Con "Ver archivos" ves la lista exacta de cada categoría.
- No entra en accesos directos ni uniones de carpetas.
- Los archivos en uso se saltean.
- Como administrador, crea un punto de restauración antes de limpiar.
- Cada limpieza queda en `%APPDATA%\Brisa\historial.json`.
