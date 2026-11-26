"""Escenarios observados en +252; nombres completados con la web de World Stage."""
from .i18n import gettext as tr
import struct

from .rules import LAYOUT_MAGIC, ROUND_DATA_OFFSET
from .metadata import normalized

STAGE_OFFSET = 252
# ID binario, nombre, personaje asociado al escenario (no jugador del combate).
STAGES = {
    4: ('Great Wall', 'Lau Chan'), 5: ('Temple', 'Kage'),
    6: ('City', 'Jacky'), 7: ('Palace', 'Lion'), 8: ('River', 'Shun Di'),
    9: ('Shrine', 'Aoi'), 10: ('Deep Mountain', 'Lei-Fei'),
    11: ('Statues', 'Akira'), 12: ('Island', 'Jeffry'),
    13: ('Broken House', 'Goh'), 14: ('Arena', 'El Blaze'),
    15: ('Ruins', 'Eileen'), 16: ('Snow Mountain', 'Wolf'),
    17: ('Octagon', 'Vanessa'), 18: ('Aurora', 'Sarah'),
    19: ('Terrace', 'Brad'), 20: ('Grassland', 'Pai Chan'),
    22: ('Genesis', 'Dural'), 39: ('Training Room', 'Jean Kujo'),
    40: ('Sumo Ring', 'Taka-Arashi'),
}
NAME_SOURCES = {
    18: 'https://virtua-fighter.com/revo/en/character/details/chara07.html',
    19: 'https://virtua-fighter.com/revo/en/character/details/chara14.html',
    20: 'https://virtua-fighter.com/revo/en/character/details/chara02.html',
    22: 'https://virtua-fighter.com/revo/en/character/details/chara20.html',
}
EVIDENCE = 'exportaciones/comprobar_escenarios_252/comprobacion.csv'


def extract_stage(block: bytes) -> dict:
    result = dict(code=None, name=None, character=None, status='unknown',
                  metadataSource='observed-stage-v1', offset=STAGE_OFFSET)
    if (len(block) < ROUND_DATA_OFFSET or block[8:28] != LAYOUT_MAGIC
            or struct.unpack_from('<I', block)[0] + 8 != len(block)):
        return result
    code = block[STAGE_OFFSET]
    result['code'] = code
    if code in STAGES:
        name, character = STAGES[code]
        result.update(name=name, character=character, status='user-verified', evidence=EVIDENCE)
        if code in NAME_SOURCES:
            result['nameSource'] = NAME_SOURCES[code]
    return result


def stage_label(stage: dict) -> str:
    if stage.get('name'):
        return f"{stage['name']} · {stage['character']}"
    if type(stage.get('code')) is int:
        return tr("Escenario desconocido · Código {code}").format(code=stage["code"])
    return tr("Desconocido")


def matches_stage(manifest: dict, selected=None) -> bool:
    if selected is None or selected == '':
        return True
    stage = manifest.get('stage') or {}
    if selected == 'unknown':
        return stage.get('name') is None
    if type(selected) is int or (isinstance(selected, str) and selected.isdecimal()):
        return stage.get('code') == int(selected)
    if not isinstance(selected, str):
        return False
    query = normalized(selected)
    return any(query in normalized(stage.get(field) or '') for field in ('name', 'character'))
