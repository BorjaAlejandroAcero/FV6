# Localización

La aplicación utiliza gettext, con los mensajes fuente en español. Los textos
visibles de Tk, la ayuda de la CLI y los errores del núcleo pasan por
`vf5replays.i18n.gettext` (alias `tr`). Los mensajes con valores variables se
traducen antes de aplicar `.format(...)`; conservar los campos entre llaves.

Para añadir un idioma:

1. Ejecutar `python3 tools/extract_messages.py` para actualizar
   `vf5replays/locales/vf5replays.pot`.
2. Crear el catálogo `vf5replays/locales/<idioma>/LC_MESSAGES/vf5replays.po`
   a partir de la plantilla y traducir sus mensajes.
3. Compilarlo con `msgfmt vf5replays.po -o vf5replays.mo` en esa carpeta.
4. Arrancar, por ejemplo, con `VF5REPLAYS_LANGUAGE=en python3 -m vf5replays gui`.

Sin esa variable se utiliza la configuración de idioma del sistema. Si falta
el catálogo o una traducción, se muestra el mensaje fuente en español. Los
catálogos se incluyen en los paquetes de instalación. El idioma se elige al
arrancar; no hay selector ni cambio de idioma de ventanas ya abiertas.

Los datos del usuario, nombres propios del juego, identificadores de protocolo,
claves JSON, nombres de columnas CSV y versiones no se traducen. Las fechas
mantienen por ahora su formato de presentación actual. El CSV de revisión utiliza
`resultado` para el marcador y `notas` exclusivamente para el usuario. Sus cabeceras
no dependen del idioma de la interfaz.

## Catálogo multilingüe de jugadores

El catálogo `players.sqlite3` vive junto al almacén predeterminado y se comparte
entre todos los almacenes abiertos. La primera búsqueda por nombre inicializa
el catálogo. La edición privada incorpora el JSON japonés de investigación y
la pública parte de un catálogo vacío. La migración de los datos privados
conserva los identificadores de las 268 fichas e importa las grafías, los alias,
las lecturas y sus fuentes. La versión del esquema se controla con
`PRAGMA user_version`. Los DAT, bundles y almacenes de repeticiones conservan su
formato. La copia de investigación queda en `investigacion_jugadores_japoneses/`
y la aplicación distribuida toma su semilla de `vf5replays/data/`.

### Esquema

| Tabla | Datos |
|---|---|
| `players` | ID estable de la ficha y evidencia histórica de personajes cuando se dispone de ella. |
| `player_names` | Grafía original por jugador, tipo (`primary`, `alias`, `variant`), etiqueta BCP 47, escritura ISO 15924 y claves de búsqueda derivadas. |
| `transcriptions` | Lectura por nombre, etiqueta y escritura de salida, sistema, método, estado, confianza opcional, versión del recurso y claves derivadas. |
| `sources` | URL o referencia, título, etiqueta de idioma y fecha de consulta opcionales. |
| `player_name_sources`, `transcription_sources` | Relacionan grafías y lecturas con fuentes y localizadores como páginas, secciones o minutos. |

Los subtags de idioma usan códigos de ISO 639 cuando corresponda. Por ejemplo,
`ja-Jpan`, `ja-Latn`, `ko-Hang`, `cmn-Hans`, `yue-Hant`, `ru-Cyrl`,
`el-Grek`, `pt-BR`, `pt-PT`, `es` y `en`. El script se indica aparte incluso
si se omite de la etiqueta. Para un alias latino de idioma incierto se puede
usar `und-Latn`. La aplicación valida localmente la estructura de las etiquetas
habituales. Los lotes de investigación deben usar subtags registrados.

### Búsqueda y conversores

La barra general, el filtro **Usuario** y `--user` en `list`, `library` y
`export-selection` comparten el mismo catálogo. El orden por relevancia prioriza
la grafía literal exacta, las equivalencias documentadas exactas, las variantes
Unicode y las coincidencias parciales documentadas. Las propuestas y la
conversión automática tienen menor peso. El orden que el usuario elija al
pulsar una cabecera tiene prioridad en la tabla.

Una clave exacta usa NFC y Unicode casefold. La comparación flexible admite
diferencias de anchura y diacríticos latinos, manteniendo los signos de otras
escrituras, como la sonorización del kana. Las equivalencias valen en las dos
direcciones. Para expandir una grafía de la repetición a toda una ficha se exige
que esa grafía identifique de forma unívoca al jugador. Si falta el catálogo,
se mantiene la búsqueda directa y la conversión local de kana. La tabla sigue
mostrando el nombre guardado en la repetición.

Cada conversor implementa `system`, `supports(language_tag)` y
`convert(text, language_tag)`, con candidatos que incluyen texto, etiqueta de
salida, escritura, sistema, método, confianza, ambigüedad y versión de recursos.
Para añadir otro idioma, se añade su módulo al registro `converters()` con sus
reglas y recursos locales. El conversor japonés usa reglas de kana a Hepburn,
variantes de vocales largas y un diccionario inicial limitado de lecturas
alternativas de kanji. Los kanji fuera de ese diccionario se consultan por las
equivalencias del catálogo cuando existen. Las lecturas ambiguas se conservan
para revisión y se pueden ver en las propuestas del conversor. La búsqueda
ordinaria no las usa para expandir identidades.

```bash
python -m vf5replays transcribe-player チュウタ --language ja-Kana
python -m vf5replays transcribe-player 光 --language ja-Jpan
```

### Lotes de investigación

El comando `import-players` acepta JSON UTF-8. El ID debe corresponder a la
identidad que el investigador ha identificado. Las variantes de escritura van
en `names` y cada lectura se adjunta al nombre original al que corresponde.

```json
{
  "format": "vf5-player-catalog",
  "schemaVersion": 1,
  "players": [{
    "id": "ejemplo-local",
    "names": [{
      "text": "ひまわり",
      "kind": "primary",
      "languageTag": "ja-Hira",
      "script": "Hira",
      "sources": [{"url": "https://example.org/torneo", "locator": "Cuadro de competición"}],
      "transcriptions": [{
        "text": "himawari",
        "languageTag": "ja-Latn",
        "script": "Latn",
        "system": "hepburn",
        "method": "kana_rules",
        "status": "proposed",
        "confidence": 0.75,
        "resourceVersion": "ja-1"
      }]
    }]
  }]
}
```

```bash
python -m vf5replays import-players lote.json --dry-run
python -m vf5replays import-players lote.json
python -m vf5replays verify-transcription 42 --source 'https://example.org/torneo' --locator 'Entrevista'
```

La previsualización informa de los recuentos y conflictos sin incorporar las
filas del lote. En un perfil nuevo, puede inicializar el catálogo con la
semilla. Solo se importan en bloque los datos válidos. Repetir un lote no crea
filas ni enlaces duplicados. Si una grafía documentada coincide con otra ficha,
se informa del conflicto. Con evidencia revisada de un homónimo, se puede
registrar el nombre en las dos fichas usando `allowSharedName: true` en el
nombre o la lectura del lote. Tras revisar una lectura ya importada,
`verify-transcription` usa su ID de `transcriptions` y añade la fuente de la
confirmación. Los lotes conservan los estados y métodos de las lecturas
existentes si llegan con valores distintos.
