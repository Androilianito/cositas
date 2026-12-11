# cositas: descarga y reproduce tu música

Programa de consola en **Python puro** (sin dependencias) para Windows 10/11 (y Linux/macOS).
Requiere **Python 3.8 o superior** (recomendado 3.12 o 3.13).

## Uso rápido

Doble clic en `cositas.bat` (o `python -m cositas`). En el menú:

1. **Descargar**: pega el enlace (puedes pegar varios separados por espacios) y elige el formato con un número:

   | # | Formato | Va a |
   |---|---|---|
   | 1 | MP4 (video, el más compatible) | carpeta de videos |
   | 2 | MP3 | carpeta de música |
   | 3 | MKV (video) | carpeta de videos |
   | 4 | M4A | carpeta de música |
   | 5 | WAV | carpeta de música |
   | 6 | GIF animado | carpeta de videos |
   | 7-9 | FLAC, OPUS, OGG | carpeta de música |

   - **Videos y GIF** se llaman como el título del video, sin los caracteres que Windows no admite
     (`< > : " / \ | ? *`); por ejemplo `Mi video: "genial"?` queda como `Mi video genial`.
   - **Audio** se guarda como `titulo@artista.ext`, para que funcionen las playlists por artista.
   - **GIF**: si el video dura más de 15 s te pregunta desde qué segundo y cuántos segundos
     (un GIF largo pesa muchísimo). Sale de 480 px de ancho máximo y 12 fps.
   - **Otras plataformas**: funciona con YouTube y con cientos de sitios más (TikTok, Instagram, Vimeo, Twitter/X, Reddit,
     SoundCloud, Bandcamp, Twitch, Facebook...), todo lo que soporte yt-dlp. Pega el enlace igual que con YouTube.
     Algunos sitios, **sobre todo TikTok**, bloquean (error 403) a los programas que no parecen un navegador;
     mira *Plataformas que dan error 403* más abajo, el programa lo resuelve casi solo.
     No se pueden bajar videos privados, los que exigen iniciar sesión (salvo que uses cookies) ni los que tienen DRM.
2. **Descargar un fragmento**: baja solo un tramo de un video o canción. Pega el enlace, elige el formato y escribe
   desde dónde y hasta dónde. Por ejemplo, de un video de 10 minutos: *Desde* `3:00` y *Hasta* `5:23`.
   - Los tiempos se pueden escribir como `3:00`, `1:02:03`, `90` (segundos) o `1h2m3s`.
   - Si dejas *Hasta* vacío, baja desde ese punto hasta el final; si dejas ambos vacíos, baja el video completo.
   - Si el final pasa de la duración, llega hasta donde termina el video.
   - El archivo lleva el tramo en el nombre, así no pisa la descarga completa:
     `Mi video (3m00s a 5m23s).mp4`, `cancion_3m00s_a_5m23s@artista.mp3`.
   - Funciona con todos los formatos (audio, video y GIF). Baja solo ese tramo, no el video entero, y en video el corte es exacto.
     Si el sitio no lo permite, el programa baja el video completo y lo recorta con ffmpeg (tarda más).
3. **Carpetas**: abrir o cambiar las carpetas de música y videos.
4. **Escuchar**, **aleatorio**, **playlists**: busca por texto y elige por número.
5. **Herramientas de descarga** (la última opción): actualizar yt-dlp, cookies, soporte para TikTok y similares, diagnóstico y estado.

**Descargar por nombre:** en vez de un enlace puedes escribir el nombre (`mike crack diamantito`). El programa busca en
YouTube, te muestra los resultados y descargas el que elijas.

**Enlaces de Spotify:** Spotify cifra su audio con DRM, así que no se puede descargar de ahí (y este programa no intenta
romper ese cifrado). Si pegas el enlace de una canción (`open.spotify.com/track/...`), el programa lee su título y artista,
busca la misma canción en YouTube, te deja elegir el resultado y guarda el archivo con el nombre de Spotify.
Álbumes y playlists de Spotify no están soportados: hazlo canción por canción. La versión de YouTube puede no ser idéntica
(otra mezcla, un video musical, etc.), por eso te pide confirmar el resultado.

## Programas que necesita para descargar

Abre `cmd` y ejecuta una sola vez:

```
winget install yt-dlp
winget install ffmpeg
winget install --id=DenoLand.Deno
```

**Deno** es obligatorio para YouTube desde noviembre de 2025: sin él, YouTube no entrega los formatos y
yt-dlp falla con `Requested format is not available`. El programa lo detecta y te ofrece instalarlo solo.

(si instalas yt-dlp con pip, usa `pip install "yt-dlp[default]"`). Cierra y vuelve a abrir la terminal después.

Para escuchar con cola y playlists conviene instalar **mpv** (<https://mpv.io>) o **VLC**.
Sin ninguno, abre la canción con tu reproductor predeterminado de Windows.

## Solución de problemas

### Plataformas que dan error 403 (TikTok y similares)

Si ves `HTTP Error 403: Forbidden` en TikTok u otro sitio que no es YouTube, el sitio está rechazando a yt-dlp porque no
parece un navegador. yt-dlp puede "hacerse pasar" por Chrome, pero necesita un componente llamado **curl_cffi** que no
siempre viene instalado (sobre todo si instalaste yt-dlp con `pip`).

El programa lo detecta y te pregunta **"¿Instalarla ahora?"**; al aceptar ejecuta
`pip install -U "yt-dlp[default,curl-cffi]"` y desde ese momento usa esa versión de yt-dlp. También puedes hacerlo
cuando quieras en *Herramientas de descarga > Instalar soporte para TikTok y similares*. Necesita Python con pip
(el mismo que usas para `cositas.bat`; si usas el `.exe`, tener Python instalado).

**Si pip no puede instalar `curl_cffi`** (pasa con versiones de Python muy nuevas, como la 3.15, que aún no tienen
paquete), el programa te ofrece una alternativa: instalar con winget el **`yt-dlp.exe` oficial**, que ya trae
`curl_cffi` incluido y no depende de tu versión de Python (`winget install yt-dlp`). Si aceptas, el programa lo usa
desde ese momento (se guarda en `config.json` como `ytdlp_path`). Si prefieres volver al de antes, borra ese valor.
Para evitar problemas en general, se recomienda Python 3.12 o 3.13.

Si ya lo tienes y el sitio sigue bloqueando, prueba en este orden:
1. Apaga la VPN o cambia de red (muchos sitios bloquean las IP de VPN).
2. Inicia sesión en el sitio con **Firefox** y usa *Herramientas de descarga > Configurar cookies*.
3. Espera unos minutos y reintenta (TikTok limita las peticiones seguidas) o prueba otro video.
4. *Actualizar yt-dlp*: estos sitios cambian seguido.

Revisa también que el enlace esté bien escrito: el programa avisa si el dominio parece una plataforma mal escrita
(por ejemplo `tnktok.com` en vez de `tiktok.com`) y ofrece corregirlo.

**"Sign in to confirm you're not a bot"** (YouTube bloquea la descarga). Es un bloqueo de YouTube, no un error del programa.
Suele pasar con VPN, redes compartidas, o tras muchas descargas seguidas. En orden:

1. Actualiza yt-dlp desde el menú (*Herramientas de descarga > Actualizar yt-dlp*) o con `winget upgrade yt-dlp`. YouTube cambia seguido y las versiones viejas fallan más.
2. Apaga la VPN y prueba de nuevo.
3. Usa las cookies de tu navegador: el programa te lo ofrece solo al ver el error, o ve a
   *Herramientas de descarga > Configurar cookies*. Debes tener la sesión de YouTube iniciada en ese navegador.
   - **Usa Firefox** (con la sesión de YouTube iniciada). Es lo que funciona de forma fiable en Windows.
   - **Evita Edge, Chrome y Brave**: cifran sus cookies y yt-dlp suele fallar con
     `Failed to decrypt with DPAPI`. Esto no se arregla actualizando ni ejecutando como administrador.
     Si te sale, entra a *Configurar cookies* y cambia a Firefox (el programa te lo ofrece solo).
   - Alternativa: exporta un `cookies.txt` con una extensión del navegador y elige esa opción.

**"Requested format is not available"** en un video de YouTube. Tiene dos causas habituales:

1. Falta **Deno** (ver arriba). El programa te ofrece instalarlo.
2. YouTube solo devuelve miniaturas con el método normal. Esto pasa sobre todo **con cookies**: el cliente que
   mejor funciona (`android_vr`) no admite cookies, y los demás exigen más comprobaciones. El programa ya lo
   enfrenta solo: si el método normal no da formatos, prueba el cliente `web_embedded` y, por último, **sin cookies**,
   y usa el que funcione. Verás un aviso como *"Funcionó con el método alternativo: ..."*.

Si ninguno funciona: *Herramientas de descarga > Diagnóstico* prueba cada método, muestra qué formatos ve yt-dlp
y guarda un informe en `Cositas\diagnostico.txt`. Actualiza yt-dlp, vuelve a exportar las cookies con la sesión
iniciada y prueba con otro video para saber si es solo ese. Algunos videos tienen restricción de edad, región o son
solo para miembros/Premium; esos no se pueden bajar sin una cuenta con acceso.

**"Falta yt-dlp" / "Falta ffmpeg"**: `winget install yt-dlp` y `winget install ffmpeg`, y reinicia la terminal.
(La opción *Actualizar yt-dlp* de Herramientas también puede instalar yt-dlp si no lo tienes.)

**Una descarga falla de repente en un sitio que antes funcionaba**: casi siempre se arregla con *Actualizar yt-dlp*.
La opción prueba `yt-dlp -U` y, si no puede (instalado con pip o winget), usa winget o pip automáticamente.

## Comandos directos

| Comando | Qué hace |
|---|---|
| `cositas` | Abre el menú |
| `cositas dl [-f FORMATO] ENLACE...` | Descarga sin abrir el menú (formato por defecto: `m4a`; opciones: mp4, mp3, mkv, m4a, wav, gif, flac, opus, ogg) |
| `cositas clip [-f FORMATO] ENLACE DESDE [HASTA]` | Descarga solo un tramo, ej.: `cositas clip -f mp3 ENLACE 3:00 5:23` (sin `HASTA` = hasta el final; `-` como `DESDE` = desde el inicio) |
| `cositas play dua levit` | Reproduce las canciones que contengan esas palabras (`-r` = aleatorio) |
| `cositas where` | Muestra dónde se guardan tus cosas |

## Dónde se guarda todo

`C:\Users\TU_USUARIO\Cositas` (cámbialo con la variable de entorno `COSITAS_HOME`).

```
Cositas/
  config.json   ajustes (carpetas, reproductor)
  music/        tus canciones (audio)
  videos/       videos y GIF descargados
  playlists/    playlists .m3u
```

Las carpetas de música y videos se pueden cambiar desde el menú (*Carpetas > Cambiar carpetas*).
Las playlists son archivos `.m3u` con rutas relativas, así que sirven aunque muevas la carpeta.

En los selectores: escribe texto para **filtrar**, números para **elegir** (`1 3 5-8` en modo múltiple),
`*` para todo, `>`/`<` para cambiar de página, Enter para cancelar.

## Icono

El icono es una flecha de descarga **blanca con fondo transparente**: `cositas\cositas.ico`
(creado a partir de `icono\icono_blanco.png`).

> **Ojo:** al ser blanco, se ve muy bien sobre fondos oscuros (barra de tareas oscura, tema oscuro) pero **casi no se ve
> sobre fondos claros** (por ejemplo, el `.exe` en el Explorador de archivos con tema claro).
> Si te pasa, usa la variante con placa oscura redondeada, que se ve en ambos:
> copia `icono\cositas_fondo_oscuro.ico` encima de `cositas\cositas.ico` y vuelve a ejecutar `build_exe.bat`
> (y `crear_acceso_directo.bat`).

- **Si usas el `.exe`**: `build_exe.bat` ya se lo pone al archivo.
- **Acceso directo con icono**: ejecuta `crear_acceso_directo.bat`. Crea "Cositas" en tu escritorio con el icono;
  apunta a `dist\cositas.exe` si ya lo compilaste, y si no, a `cositas.bat`. Luego puedes anclarlo a la barra de tareas
  (clic derecho > *Anclar a la barra de tareas*).
- **Ventana de la consola**: al abrir con `cositas.bat` en la consola clásica de Windows 10, la ventana muestra el icono.
  En *Windows Terminal* (por defecto en Windows 11) el icono de la ventana lo decide la aplicación y no cambia.
- **Cambiar el icono**: reemplaza `icono\icono_blanco.png` por tu imagen (PNG, de preferencia con fondo transparente)
  y ejecuta `python icono\crear_icono.py` (necesita `pip install pillow`). Con `--placa` crea la variante con placa oscura.
  Si tu imagen tiene contorno negro, se refuerza solo en los tamaños chicos para que no se desvanezca.
  `icono\icono_negro_original.png` es la versión anterior (flecha negra con contorno).

## Crear un `.exe` (opcional)

Con Python instalado, doble clic en `build_exe.bat`. Genera `dist\cositas.exe`, un solo archivo y con icono.
El `.exe` sí necesita que yt-dlp, ffmpeg y Deno estén instalados aparte (ver arriba) para descargar.
(Algunos antivirus marcan por error los `.exe` hechos con PyInstaller; es un falso positivo conocido.)
