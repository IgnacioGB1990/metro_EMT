# ¿Qué pasa por Madrid? · Metro y EMT en directo

Un día entero del Metro de Madrid y de los autobuses de la EMT, con cada tren y cada autobús moviéndose por su
trazado según el horario oficial (GTFS). Por ejemplo: cómo se mueve Madrid un martes a las 8:30.

En línea: **https://quepasapormadrid.igbdata.com**

```
data/raw/gtfs_metro.zip  ─┐                        web/data/calendar.js (fecha → día tipo, 60 días)
data/raw/gtfs_emt.zip    ─┼─► pipeline/build.py ─► web/data/day_d0.js … day_d5.js (un archivo por día tipo)
(gtfs_cercanias / ligero)─┘
../madrid/data/raw/osm_* ──► pipeline/base.py  ─► web/data/base.js  (calles OSM + distritos)
                                                  web/index.html    (visor, canvas 2D, sin dependencias)
```

## Ver la animación

Abre `web/index.html` con doble clic: los datos van en scripts `.js`, así que no hace falta servidor.

La página arranca **en el día y la hora actuales de Madrid, en directo a 1×**: cada tren y cada autobús está donde
le toca según el horario programado de hoy (no es GPS en vivo). Antes de las 4:00 sigue siendo el día de servicio
anterior (últimos trenes y búhos, 24:00–28:00). Siempre muestra la hora y el minuto actuales: no hay selector de
día ni de hora. El panel muestra la hora con segundos y cuántos vehículos circulan. Con **H** se oculta el panel (para grabar vídeo): el mapa queda limpio, solo con la leyenda de líneas y una
pequeña tarjeta arriba «Pulsa H para ver el panel».

- **H** oculta el panel · arrastra para mover y rueda para hacer zoom.
- Pasa el ratón por encima de un tren o un autobús para ver su línea, su destino y su hora de salida y de llegada.
- Pulsa una línea de metro (en el panel, en la leyenda o un tren en el mapa) para resaltarla; Mayús + clic añade más.
  Al pinchar una estación se resaltan todas las líneas que paran en ella.
- **Tu ubicación.** Al abrir, la página pregunta si puede usarla. Si aceptas, te marca con un icono de persona,
  «Estás aquí» y la estación de metro más cercana (distancia y minutos a pie), y centra el mapa en ti si estás a menos
  de 35 km de Sol. La ubicación no sale del navegador. El botón **📍** (junto a la hora) la activa, la recentra o la quita, y
  `?geo=0` evita la pregunta (útil para grabar). Chrome la da también abriendo el archivo con doble clic; si tu navegador
  se niega, ábrela con un servidor local:
  `python3 -m http.server 8650 --directory web` y entra en http://localhost:8650.
- **Ruta a pie.** Junto a «Estás aquí» se dibuja siempre el camino por calles hasta la boca de metro más cercana a pie
  (no en línea recta), con metros y minutos (4,8 km/h); tocar el cartel vuelve a encuadrar la ruta. Sale de `pipeline/walk.py`: calles, aceras y sendas de
  OpenStreetMap (sin autopistas) como grafo de 155.000 cruces; la ruta se calcula en el navegador con Dijkstra y elige,
  entre todas las bocas de metro a menos de 3,5 km, la que queda más cerca andando.
- **Próximos trenes.** Pincha una estación y sale una ficha con los tres próximos trenes de cada línea en cada sentido
  («→ Valdecarros 2 min · 5 min · 9 min»), según el horario programado y la hora que marca el reloj. Se actualiza sola;
  Esc o clic en el mapa la cierra. Con tu ubicación activa, el botón **🚶 Ruta a pie desde mi ubicación** dibuja el
  camino por calles hasta la boca más cercana de esa estación (sin límite de distancia); **Quitar** vuelve a la
  estación más cercana. Sin ubicación, el botón la pide y traza la ruta en cuanto llega.
- **¿A dónde vas?** Justo debajo de Bus / Metro hay un buscador de direcciones: escribe calle y número («alcala 120»,
  «gran via 32») y elige en la lista. Pone un pin en ese portal y muestra las 3 estaciones de metro y las 5 paradas de
  autobús más cercanas **a pie** (por calles, no en línea recta), con metros, minutos y qué líneas paran. La primera
  sale con su ruta a pie dibujada; al pinchar otra, se dibuja la suya y se abre su ficha de próximos trenes o
  autobuses. Si eliges solo la calle, el mapa la encuadra y te pide el número. Sale de `pipeline/addr.py`: callejero
  oficial del Ayuntamiento de Madrid (213.758 portales con coordenadas, datos.madrid.es, CC BY 4.0).
- **Ruta desde tu ubicación.** Con la ubicación activa, al elegir un destino se calcula el camino más rápido:
  andando todo el camino, o a pie + metro (con transbordos) + a pie. Usa la red peatonal para los tramos a pie
  (4,5 km/h), los tiempos entre estaciones del horario de Metro, una espera de media frecuencia de cada línea a esa
  hora y 4 min por transbordo. El panel muestra los pasos («Camina 5 min hasta Sol · Línea 2 dirección Las Rosas,
  5 paradas hasta Goya · cambia a la 4…») y la hora de llegada; el mapa dibuja los tramos a pie en azul y los de
  metro con el color de cada línea. Con **Bus** seleccionado, la ruta se calcula en autobús EMT (andando + uno o varios buses, con transbordos en la misma parada o cruzando a otra cercana) y se resaltan solo los buses de esas líneas. Pulsa un paso para resaltarlo en el
  mapa (y otra vez para ver la ruta entera).
  Los tramos a pie se dibujan con puntos; con `?walk=step1` (huellas en fila), `feet`, `step2`, `step3`,
  `arrows`, `dash` o `march` en la URL se ven otros estilos.
- **Móvil.** En pantallas estrechas el mapa ocupa toda la pantalla y el panel queda como una barra fina «Ver panel»
  abajo; al tocarla se despliega a pantalla completa («Ocultar panel» lo vuelve a plegar; también se abre al tocar un
  buscador). El destino tiene botón **Buscar**: calcula la
  ruta y pliega el panel para enseñarla en el mapa. Pellizca para hacer zoom y arrastra con un dedo; la ficha de
  estación sale arriba a lo ancho; los encuadres usan el hueco libre sobre la hoja.
- **Paradas de autobús.** En modo Bus, al acercarte aparecen todas las paradas de la EMT con un icono de marquesina;
  al tocarlas se abre su ficha con las llegadas en tiempo real (o el horario programado si la API no responde).
- **Nombres de calles.** Aparecen al hacer zoom: primero las grandes (Castellana, Gran Vía, Alcalá…), luego
  las normales y, muy cerca, las residenciales. Van en gris tenue, siguiendo la calle, sin pisarse entre ellas ni
  con las estaciones. Salen de OpenStreetMap (`pipeline/names.py` → `web/data/names.js`, 0,4 MB).
- **Desde / Hasta.** El buscador tiene dos campos. «Desde» parte de tu ubicación («Mi ubicación», en azul) o de
  cualquier dirección que escribas; el botón ⌖ de su derecha vuelve a usar tu ubicación (y la pide si hace falta).
  Con una dirección de origen, el mapa la marca en verde y la ruta se calcula desde ahí aunque te muevas.
- **Líneas de autobús.** En modo Bus, el panel lista las 238 líneas de la EMT con un buscador (número o nombre:
  «27», «N1», «Aeropuerto»). Al pulsar una, se dibuja su recorrido con un color propio, sus paradas y sus autobuses
  con halo; Mayús + clic añade más líneas, cada una con su color. Pinchar un autobús resalta su línea, y pinchar una
  parada de la línea abre su ficha con los próximos autobuses de todas las líneas que paran allí (horario programado).
- La página abre en modo **Bus**; `?mode=metro` la abre en Metro. Los trenes se dibujan como icono y cada
  autobús con su número de línea.
- Parámetros de URL: `index.html?mode=metro&lines=3,10&panel=0`. Solo para pruebas o vídeo: `&date=2026-12-15&t=08:30`
  fija otro día y hora (sin ellos, siempre en directo).

## Tiempo real de la EMT

La EMT da sus llegadas reales por parada a través de MobilityLabs (hace falta cuenta y aplicación registrada).
`proxy.py` las pide desde tu Mac, así las credenciales nunca llegan al navegador:

```bash
# .env en esta carpeta (está en .gitignore)
EMT_CLIENT_ID=...
EMT_PASS_KEY=...

python3 proxy.py          # y abre http://localhost:8651
```

En directo, al pinchar una parada de autobús la ficha muestra **EN VIVO · EMT**: minutos y distancia de
los próximos autobuses según la EMT, y sus posiciones GPS en el mapa (círculos verdes con el número de línea) cuando
la API las da. El proxy reutiliza el token de acceso y guarda cada parada 15 s para no gastar cupo. Sin proxy, o
fuera del directo, la ficha usa el horario programado. `http://localhost:8651/api/arrivals?stop=72&raw=1` enseña la
respuesta de la EMT tal cual (no contiene credenciales).

## Publicar (Vercel · quepasapormadrid.igbdata.com)

La web es estática (`web/`) y el tiempo real de la EMT lo sirven dos funciones de Vercel (`api/ping.js`,
`api/arrivals.js`) que hacen lo mismo que `proxy.py`: guardan las credenciales y piden las llegadas a MobilityLabs.
`vercel.json` ya le dice a Vercel que publique `web/` sin compilar nada.

1. En Vercel: **Add New → Project → Import** el repositorio de GitHub. Framework «Other»; no toques nada más.
2. **Settings → Environment Variables**: `EMT_CLIENT_ID` y `EMT_PASS_KEY` (las mismas del `.env`). Vuelve a
   desplegar para que las lea. Sin ellas la web funciona igual, solo con el horario programado.
3. **Settings → Domains → Add**: `quepasapormadrid.igbdata.com`. Como el DNS de igbdata.com está en Vercel, el
   subdominio queda listo solo (con HTTPS, necesario para la ubicación del móvil).

Cada `git push` a `main` vuelve a publicar. Los horarios preparados cubren 60 días (`web/data/calendar.js`); fuera
de ese rango la web usa el mismo día de la semana, así que conviene regenerar los datos (ver abajo) cada mes o dos.

## Lienzo para vídeo

El panel ya no tiene opciones de vídeo. Para grabar, usa la grabación de pantalla del sistema con el panel oculto (H) y,
si quieres un tamaño fijo, `?size=1920x1080`, `?size=1080x1920` (vertical) o `?size=2160x2160` en la URL.

## Reconstruir los datos

Solo usa la biblioteca estándar de Python.

```bash
python3 pipeline/base.py                       # mapa base desde ../madrid/data/raw (una vez)
python3 pipeline/walk.py                       # red peatonal para la ruta a pie (una vez, ~10 s)
python3 pipeline/addr.py                       # direcciones (data/raw/madrid_direcciones.csv, de datos.madrid.es)
python3 pipeline/names.py                      # nombres de calles (../madrid/data/raw/osm_madrid_roads.geojson.gz)
python3 pipeline/build.py                      # calendario de 60 días desde ayer (~2-3 min)
python3 pipeline/build.py --from 2027-03-01 --days 30
```

GTFS en `data/raw/` (el modo sale del nombre del archivo):

| Archivo | Fuente |
|---|---|
| `gtfs_emt.zip` | EMT Madrid, Mobility Database `mdb-793` |
| `gtfs_metro.zip` | Metro de Madrid (CRTM), Mobility Database `mdb-794`, versión del 27/03/2025 (válida hasta el 26/03/2026; la del 31/05/2025 no trae la línea 3) |
| `gtfs_ligero.zip` (opcional) | Metro Ligero (CRTM), `mdb-2802` |
| `gtfs_cercanias.zip` (opcional) | Cercanías (CRTM), `mdb-2720` |

## Qué hace `build.py`

1. **Calendario.** Para cada fecha, `calendar.txt` + `calendar_dates.txt` → servicios que circulan. Las fechas con los
   mismos servicios comparten un «día tipo» (lunes a jueves, viernes, sábado, domingo, festivos), así que 60 días
   ocupan 6 archivos.
2. **Festivos y feeds de periodos distintos.** Un día es festivo si algún GTFS que lo cubre le añade un servicio de
   domingo (la EMT lo hace el 25 de diciembre, el 1 y el 6 de enero). Si un GTFS no cubre la fecha (el de Metro llega
   hasta marzo de 2026 y el de la EMT empieza en diciembre de 2026), usa una fecha de su calendario del mismo tipo
   (o domingo si es festivo) unas 52 semanas antes y sin excepciones propias. El vídeo lo indica en los créditos.
3. **Frecuencias.** Metro y EMT publican sus horarios con `frequencies.txt` y se expanden en un viaje por salida. La EMT
   repite la misma franja («de 10:00 a 19:59, cada 360 s») en todos los viajes de un mismo autobús que caen dentro, así que
   cada franja se expande una sola vez por línea, trazado y destino. Sin eso salían 70.000 autobuses a la vez en lugar de
   unos 2.000.
4. **Geometría.** `shapes.txt` → metros en UTM 30N (EPSG:25830, el mismo sistema que el Catastro) con origen en la Puerta
   del Sol, simplificado a 2 m. Un viaje sin trazado va en línea recta entre sus paradas.
5. **Paradas sobre la línea.** Cada parada se proyecta sobre el trazado de forma monótona; la búsqueda se corta 1,5 km
   después de una coincidencia a menos de 40 m, para que en líneas circulares (L6, L12) o en autobuses que vuelven por
   la misma calle no salte a la siguiente pasada.
6. **Horas iguales.** En los horarios de autobús varias paradas seguidas comparten el mismo minuto; se reparten por
   distancia entre las paradas con hora distinta, y así los autobuses avanzan sin saltos.
7. **Compresión.** Los viajes con el mismo trazado, paradas y destino comparten un «patrón»; cada viaje guarda solo su
   hora de salida y los desfases de llegada y salida de cada parada (uint16, segundos).

Las estaciones salen de las paradas que usan los trenes ese día: los andenes de cada línea se agrupan por nombre
(sin acentos ni mayúsculas) si están a menos de 600 m, y el nombre con acentos se toma de OpenStreetMap
(`../madrid/data/raw/osm_metro.json.gz`).

En el visor, los trenes frenan al llegar a las estaciones (suavizado *smoothstep* entre paradas) y los autobuses van a
velocidad constante.

## Créditos y licencias

- Horarios: GTFS de Metro de Madrid (Consorcio Regional de Transportes de Madrid, licencia en crtm.es) y de la EMT de Madrid,
  vía Mobility Database.
- Calles: © colaboradores de OpenStreetMap (ODbL). Distritos: Ayuntamiento de Madrid (sigma.madrid.es).
